"""Cofre de identidades de UMA requisição à IA.

Nada que identifique alguém sai do sistema: nem nome, nem endereço, nem os ids internos (UUID) do aluno, da escola ou
dos docentes. Cada pessoa vira um pseudônimo fixo da requisição ([ALUNO], [ESCOLA], [DOCENTE_1], [RESPONSAVEL_1]...);
o sistema sabe de qual aluno é o pedido, então relaciona a resposta pelo contexto da própria requisição, e o cofre
devolve os nomes reais só na resposta (deanonymize), nunca no que é enviado.

O cofre é montado a partir do cadastro (é a "recuperação" das entidades sensíveis daquele aluno) e aplica, em qualquer
texto livre, as regras de `document_anonymizer.anonymize_text`: nomes conhecidos (inteiros e por partes), CPF, CNPJ, RG,
e-mail, telefone, CEP, endereço, data de nascimento, campos rotulados ("Mãe: ...") e "Dra. Fulana".
"""
import re
from datetime import date
from typing import Iterable, Optional

from core.services.document_anonymizer import anonymize_text, scrub_patterns

_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
STUDENT = "[ALUNO]"
SCHOOL = "[ESCOLA]"


class PiiMap(dict):
    """dict pseudônimo -> nome real (é o que `deanonymize` usa na resposta) + as regras para limpar o que é enviado."""

    def __init__(self, *, student: tuple[str, Optional[str]] = ("", None), school: tuple[str, Optional[str]] = ("", None),
                 teachers: Iterable[tuple[str, str]] = (), guardians: Iterable[str] = (), therapists: Iterable[str] = (),
                 birth_date: Optional[date] = None, municipality: Optional[str] = None):
        super().__init__()
        self._uuids: dict[str, str] = {}
        self._id_names: dict[str, str] = {}
        self._person_names: dict[str, str] = {}
        self._birth_date = birth_date

        student_id, student_name = student
        if student_name:
            self[STUDENT] = student_name
            self._person_names[student_name] = STUDENT
            first = student_name.split()[0]
            if len(first) >= 3:  # primeiro nome curto (Ana, Léo) também sai: partes com menos de 4 letras são ignoradas
                self._person_names.setdefault(first, STUDENT)
        if student_id:
            self._uuids[student_id] = STUDENT
        school_id, school_name = school
        if school_name:
            self[SCHOOL] = school_name
            self._id_names[school_name] = SCHOOL
        if school_id:
            self._uuids[school_id] = SCHOOL
        if municipality:  # nome da cidade identifica a escola (e a criança) em municípios pequenos
            self._id_names[municipality] = "[MUNICIPIO]"
        for n, (tid, name) in enumerate(teachers, 1):
            token = f"[DOCENTE_{n}]"
            if name:
                self[token] = name
                self._person_names[name] = token
            if tid:
                self._uuids[tid] = token
        for prefix, names in (("RESPONSAVEL", guardians), ("TERAPEUTA", therapists)):
            for n, name in enumerate(dict.fromkeys(x for x in names if x and x.strip()), 1):
                token = f"[{prefix}_{n}]"
                self[token] = name
                self._person_names.setdefault(name, token)

    def scrub(self, text: str) -> str:
        """Texto pronto para sair do sistema: ids internos e dados pessoais trocados por pseudônimos/marcadores."""
        if not text:
            return text or ""
        for raw_id, token in self._uuids.items():
            text = text.replace(raw_id, token)
        text = _UUID.sub("[REGISTRO]", text)  # ids internos de registros (diário, PDI...) também não saem
        text = anonymize_text(text, id_names=self._id_names, person_names=self._person_names, birth_date=self._birth_date)
        return generalize(text)


# ── generalização (anonimização, não só pseudonimização): tira os quase-identificadores ──────────────────────────
_CITY_UF = re.compile(r"\b[A-ZÀ-Ý][\wÀ-ÿ'’-]+(?:\s+(?:d[aeo]s?\s+)?[A-ZÀ-Ý][\wÀ-ÿ'’-]+)*\s*[/-]\s*(?:AC|AL|AP|AM|BA|CE|DF|ES|GO|MA|MT|MS|MG|PA|PB|PR|PE|PI|RJ|RN|RS|RO|RR|SC|SP|SE|TO)\b")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:[+-]\d{2}:?\d{2}|Z)?)?\b")
_BR_DATE = re.compile(r"\b\d{1,2}/(\d{1,2})/(\d{4})\b")


def generalize(text: str) -> str:
    """Datas exatas viram mês/ano e "Cidade/UF" vira [LOCAL]: a combinação dia + lugar + perfil identificava a criança."""
    text = _CITY_UF.sub("[LOCAL]", text)
    text = _ISO_DATE.sub(lambda m: f"{m.group(2)}/{m.group(1)}", text)
    return _BR_DATE.sub(lambda m: f"{int(m.group(1)):02d}/{m.group(2)}", text)


def age_band(age) -> str:
    """Idade exata vira faixa (quase-identificador)."""
    try:
        n = int(str(age).strip().split()[0])
    except (ValueError, IndexError, TypeError):
        return "não informada"
    for top, label in ((3, "até 3 anos"), (5, "4 a 5 anos"), (7, "6 a 7 anos"), (10, "8 a 10 anos"), (14, "11 a 14 anos")):
        if n <= top:
            return label
    return "15 anos ou mais"


def general_diagnosis(diagnosis: Optional[str], support_level: Optional[str]) -> str:
    """Diagnóstico livre (pode citar CID, laudo, médico) vira só a categoria e o nível de suporte."""
    text = (diagnosis or "").lower()
    base = "TEA" if any(k in text for k in ("tea", "autis", "f84")) or support_level else "não informado"
    return f"{base}, nível de suporte {support_level}" if support_level else base


_GUARDIAN_SPLIT = re.compile(r"[,;\n/]|\s+e\s+")


def guardian_names(raw: Optional[str]) -> list[str]:
    """Nomes dos responsáveis do cadastro: lista JSON ([{"name": ...}] ou ["..."]) ou texto livre
    ("Maria Souza (mãe); João Souza - pai") -> ["Maria Souza", "João Souza"]."""
    import json
    try:
        items = json.loads(raw) if raw else []
    except Exception:
        items = None
    if isinstance(items, list):
        names = [(i.get("name") or i.get("nome") or "") if isinstance(i, dict) else str(i) for i in items]
        return [n.strip() for n in names if n and n.strip()]
    out = []
    for part in _GUARDIAN_SPLIT.split(raw or ""):
        name = re.sub(r"\(.*?\)|-\s*\w+$|:\s*", " ", part).strip(" -–:")
        name = re.sub(r"(?i)^(m[ãa]e|pai|av[óô]|tia|tio|respons[áa]vel)\s*", "", name).strip()
        if len(name) >= 3 and any(c.isalpha() for c in name):
            out.append(name)
    return out


__all__ = ["PiiMap", "STUDENT", "SCHOOL", "guardian_names", "scrub_patterns", "generalize", "age_band", "general_diagnosis"]
