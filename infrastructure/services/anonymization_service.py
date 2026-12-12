"""Anonymization service — strips PII before sending data to Gemini.

Pipeline:
  1. On create/update: repositories compute anonymized JSON and store it in
     `anonymized_data` column (TEXT, JSON-encoded) of each table.
  2. At prompt-build time: AnonymizationService reads the pre-computed columns —
     never touches PII fields.
  3. After Gemini responds: deanonymize() replaces UUIDs with real names.

What is stripped per entity:
  Student   → name, birth_date, guardians  | kept: id, school_id, age, grade, class_name, diagnosis
  School    → name, cnpj, address_city     | kept: id, institution_type
  Teacher   → name, email, phone           | kept: id, school_id, specialization
  DiaryEntry→ teacher_name                 | kept: student_id, diary_date, presence, all activity fields
  CaseStudy → studentName, schoolName, mainTeacher, supportTeacher, submitted_by
"""

import re
import json
import logging
from datetime import date as date_type
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from infrastructure.database_context.database import Database
from infrastructure.models.student import Student
from infrastructure.models.school import School
from infrastructure.models.teacher import Teacher
from infrastructure.models.teacher_student_link import TeacherStudentLink
from infrastructure.models.diary_entry import DiaryEntry
from infrastructure.models.pdi import Pdi
from infrastructure.models.generated_pei import GeneratedPei
from infrastructure.models.case_study_submission import CaseStudySubmission
from infrastructure.models.pei_kanban_card import PeiKanbanCard
from infrastructure.models.pei_kanban_entry import PeiKanbanEntry
from infrastructure.models.bncc import BnccSkill
from infrastructure.models.diary_summary import DiarySummary
from infrastructure.utils.diary_custom import parse_custom_answers
from infrastructure.models.bncc import SkillReport
from infrastructure.models.functional_profile import FunctionalProfile
from infrastructure.models.student_document import StudentDocument, StudentDocumentChunk
from core.services.functional_profile_content import format_functional_profile
from core.services.pii_vault import PiiMap, guardian_names, age_band, general_diagnosis
from infrastructure.models.municipality import Municipality
from infrastructure.models.parent_student_link import ParentStudentLink
from infrastructure.models.therapist_student_link import TherapistStudentLink
from infrastructure.models.user_profile import UserProfile
from infrastructure.utils.case_study_answers import normalize_answers

# Limite de texto dos anexos enviado à IA numa geração (caracteres, já anonimizados)
DOCUMENT_CONTEXT_MAX_CHARS = 12000

logger = logging.getLogger(__name__)

# ── Pure anonymization functions (called at write time in repositories) ────────

def anon_student(student: dict) -> dict:
    """Keep only non-PII student fields. Called in StudentRepository on create/update."""
    return {
        "student_id": student.get("id") or "",
        "school_id": student.get("school_id") or "",
        "age": student.get("age") or "",
        "grade": student.get("grade") or "",
        "class_name": student.get("class_name") or "",
        "diagnosis": student.get("diagnosis") or "",
    }


def anon_school(school: dict | None) -> dict:
    """Keep only non-PII school fields."""
    if not school:
        return {}
    return {
        "school_id": school.get("id") or "",
        "institution_type": school.get("institution_type") or "",
    }


def anon_teacher(teacher: dict) -> dict:
    """Keep only non-PII teacher fields."""
    return {
        "teacher_id": teacher.get("id") or "",
        "school_id": teacher.get("school_id") or "",
        "specialization": teacher.get("specialization") or "",
    }


def format_skill_report(title: str, content: dict, name_map: dict[str, str], max_chars: int = 20000) -> str:
    """Texto compacto de um relatório de habilidades BNCC para o contexto da IA.

    Habilidades com nota 0 e SEM observação não vão para a IA, nem o código: não acrescentam informação sobre o aluno.
    Com observação (ou resumo), entram mesmo com nota 0; as de 1 a 5 estrelas entram sempre.
    Observações livres passam por reanonimização (nome real → ID), como os resumos."""
    f = content.get("filters", {})
    s = content.get("summary", {})
    lines = [
        f"=== RELATÓRIO DE HABILIDADES BNCC — {title} ===",
        "Notas de 0 a 5 dadas pelo professor (0 = habilidade ainda não consolidada, 5 = totalmente consolidada).",
        f"Gerado em {str(content.get('generated_at', ''))[:10]} | Anos: {', '.join(f.get('grades') or []) or 'todos'}"
        f" | quantidade por nota: " + ", ".join(f"{n}={v}" for n, v in sorted((s.get('by_score') or {}).items()) if str(n) != "0"),
    ]
    for group in content.get("groups", []):
        areas = [(a["area"], [sk for sk in a["skills"]
                                if (sk.get("score") or 0) > 0 or str(sk.get("summary") or sk.get("observation") or "").strip()])
                 for a in group["areas"]]
        if not any(skills for _, skills in areas):
            continue  # ano sem nenhuma habilidade com nota ou observação
        lines.append(f"\n## {group['grade']}")
        for area_name, skills in areas:
            if not skills:
                continue
            lines.append(f"{area_name}:")
            for sk in skills:
                obs = sk.get("summary") or sk.get("observation")
                line = f"- {sk['code']} (nota {sk['score']}): {sk['description']}"
                if obs:
                    line += f" | Resumo: {reanonymize(obs, name_map)}"
                lines.append(line)
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n[... relatório truncado por tamanho ...]"
    return text


def anon_diary_entry(entry: dict, school_id: str = "") -> dict:
    """Strip teacher_name; keep all activity/observation fields. Called in DiaryRepository."""
    presenca = entry.get("presence") or "Não informado"
    is_present = presenca.lower() == "presente"

    data: dict = {
        "student_id": entry.get("student_id") or "",
        "school_id": school_id,
        "diary_date": str(entry.get("diary_date") or ""),
        "presence": presenca,
    }

    if is_present:
        data["activities"] = {
            "teacher_attention": entry.get("teacher_attention") or "",
            "followed_agreements": entry.get("followed_agreements") or "",
            "activity_interest": entry.get("activity_interest") or "",
            "had_lunch": entry.get("had_lunch") or "",
            "participated_in_play": entry.get("participated_in_play") or "",
            "completed_activities": entry.get("completed_activities") or "",
            "bathroom_use": entry.get("bathroom_use") or "",
        }
        # Perguntas personalizadas do aluno e rótulos alterados das perguntas padrão
        if entry.get("custom_answers"):
            data["custom_questions"] = [{"question": c["label"], "answer": c["answer"]} for c in entry["custom_answers"]]
        if entry.get("question_labels"):
            data["activity_question_labels"] = entry["question_labels"]
        if entry.get("open_observation"):
            data["open_observation"] = entry["open_observation"]
    else:
        if entry.get("absence_reason"):
            data["absence_reason"] = entry["absence_reason"]

    return data


CASE_STUDY_PII_KEYS = {
    "studentName", "schoolName", "mainTeacher", "supportTeacher",
    "nomeAluno", "nomeEscola",
}


def anon_case_study(case: dict) -> dict:
    """Strip PII answer fields from a case study. Kept: student_id, behavioral/pedagogical answers."""
    # Normaliza respostas fechadas legadas ("Yes"/"No" salvas com a UI em inglês)
    # pro valor canônico em português, pra IA sempre ver o mesmo vocabulário.
    answers = normalize_answers(case.get("answers") or {})
    clean_answers = {k: v for k, v in answers.items() if k not in CASE_STUDY_PII_KEYS and v not in (None, "", [], {})}
    return {
        "student_id": case.get("student_id") or "",
        "submitted_at": (case.get("submitted_at") or "")[:10],
        "answers": clean_answers,
    }


# ── De-anonymization ──────────────────────────────────────────────────────────

def build_deanon_map(
    student: dict,
    school: dict | None,
    teachers: list[dict],
) -> dict[str, str]:
    """Build UUID → real name map for replacing UUIDs in Gemini output."""
    name_map: dict[str, str] = {}

    if (sid := student.get("id")) and (sname := student.get("name")):
        name_map[sid] = sname
    if school:
        if (scid := school.get("id")) and (scname := school.get("name")):
            name_map[scid] = scname
    for t in teachers:
        if (tid := t.get("id")) and (tname := t.get("name")):
            name_map[tid] = tname

    return name_map


async def load_pii_map(session, student_id: str) -> PiiMap:
    """Cofre da requisição: tudo o que identifica o aluno e as pessoas ligadas a ele, lido do cadastro."""
    student = await session.get(Student, student_id)
    if not student:
        return PiiMap()
    school = await session.get(School, student.school_id) if student.school_id else None
    municipality = await session.get(Municipality, school.municipality_id) if school and school.municipality_id else None
    teachers = (await session.execute(
        select(Teacher.id, Teacher.name).join(TeacherStudentLink, TeacherStudentLink.teacher_id == Teacher.id)
        .where(TeacherStudentLink.student_id == student_id, TeacherStudentLink.deleted == False)  # noqa: E712
        .order_by(TeacherStudentLink.created_at))).all()
    parents = (await session.execute(
        select(UserProfile.full_name).join(ParentStudentLink, ParentStudentLink.parent_user_id == UserProfile.id)
        .where(ParentStudentLink.student_id == student_id, ParentStudentLink.deleted == False))).scalars().all()  # noqa: E712
    therapists = (await session.execute(
        select(UserProfile.full_name).join(TherapistStudentLink, TherapistStudentLink.therapist_user_id == UserProfile.id)
        .where(TherapistStudentLink.student_id == student_id, TherapistStudentLink.deleted == False))).scalars().all()  # noqa: E712
    return PiiMap(
        student=(student.id, student.name), school=(school.id, school.name) if school else ("", None),
        teachers=[(tid, name) for tid, name in teachers], guardians=[*guardian_names(student.guardians), *[p for p in parents if p]],
        therapists=[t for t in therapists if t], birth_date=student.birth_date,
        municipality=municipality.name if municipality else None,
    )


def deanonymize(text: str, name_map: dict[str, str]) -> str:
    """Troca os pseudônimos da resposta da IA ([ALUNO], [ESCOLA]...) pelos nomes reais."""
    for uuid, real_name in name_map.items():
        text = text.replace(uuid, real_name)
    return text


def neutralize(text: str) -> str:
    """Textos de análise da IA não levam nome: troca os pseudônimos por termos genéricos em vez dos nomes reais."""
    # "a aluna [ALUNO]" / "Escola [ESCOLA]": o substantivo já está no texto, basta tirar o pseudônimo
    text = re.sub(r"\b(alun[oa]|estudante|escola|docente|professora?)\s+\[(?:ALUNO|ESCOLA|DOCENTE)(?:_\d+)?\]", r"\1", text, flags=re.I)
    contractions = {"de": "do(a)", "do": "do(a)", "da": "do(a)", "ao": "ao(à)", "à": "ao(à)", "pelo": "pelo(a)",
                    "pela": "pelo(a)", "no": "no(a)", "na": "no(a)", "o": "o", "a": "a"}

    def person(noun: str):
        def sub(m: re.Match) -> str:
            prep = (m.group(1) or "").strip()
            out = f"{contractions.get(prep.lower(), prep)} {noun}" if prep else f"o(a) {noun}"
            start = m.start() == 0 or re.search(r"[.!?:]\s*$|\n\s*$", m.string[:m.start()])
            return out[0].upper() + out[1:] if start or (prep and prep[0].isupper()) else out
        return sub

    prefix = r"(?:\b(de|do|da|ao|à|pelo|pela|no|na|o|a)\s+)?"
    text = re.sub(prefix + r"\[ALUNO(?:_\d+)?\]", person("estudante"), text, flags=re.I)
    text = re.sub(prefix + r"\[DOCENTE(?:_\d+)?\]", person("docente"), text, flags=re.I)
    feminine = {"o": "a", "a": "a", "no": "na", "na": "na", "do": "da", "da": "da", "ao": "à", "à": "à",
                "pelo": "pela", "pela": "pela"}
    text = re.sub(r"(?:\b(o|a|no|na|do|da|ao|à|pelo|pela)\s+)?\[ESCOLA(?:_\d+)?\]",
                  lambda m: f"{feminine[m.group(1).lower()] if m.group(1) else 'a'} escola", text, flags=re.I)
    return re.sub(r"\[[A-ZÀ-Ú]+(?:_\d+)?\]", "(dado omitido)", text)


def reanonymize(text: str, name_map: dict[str, str]) -> str:
    """Inverso de deanonymize(): troca nomes reais pelo identificador anonimizado.

    Usado para conteúdo que já foi salvo com nome real (ex.: Resumo Diário — o
    chat que o gera não passa pelo pipeline de anonimização) antes de reenviá-lo
    como contexto para o Chat/PEI, que precisa ficar anonimizado.
    Com o cofre (PiiMap), aplica todas as regras: nomes conhecidos, ids internos e dados pessoais."""
    if isinstance(name_map, PiiMap):
        return name_map.scrub(text)
    for uuid, real_name in name_map.items():
        if real_name:
            text = text.replace(real_name, uuid)
    return text


# ── Service class ─────────────────────────────────────────────────────────────

class AnonymizationService:
    """Reads pre-computed anonymized_data columns and assembles the Gemini context."""

    def __init__(self, database: Database):
        self._db = database

    async def build_context(
        self,
        student_id: str,
        diary_limit: int = 10,
        sources: list[str] | None = None,
        diary_date_from: str | None = None,
        diary_date_to: str | None = None,
        family_diary_date_from: str | None = None,
        family_diary_date_to: str | None = None,
        therapy_diary_date_from: str | None = None,
        therapy_diary_date_to: str | None = None,
        kanban_date_from: str | None = None,
        kanban_date_to: str | None = None,
        diary_summary_since: str | None = None,
        period_from: str | None = None,
        period_to: str | None = None,
    ) -> tuple[str, dict[str, str]]:
        """Return (anonymized_context_str, deanon_map).

        Reads from `anonymized_data` columns — never touches PII fields.
        Falls back to computing on-the-fly for rows that predate the migration
        (anonymized_data IS NULL).

        sources: optional list of sections to include. When None or empty, all sections are included.
        Valid values: 'student', 'school', 'teacher', 'diary', 'case_study' (RAG only), 'pdi', 'generated_pei'.
        When sources is None or empty, all sections are included.
        """
        # período geral (chat): vale para todas as fontes com data, salvo filtro próprio da fonte
        p_from = date_type.fromisoformat(period_from[:10]) if period_from else None
        p_to = date_type.fromisoformat(period_to[:10]) if period_to else None
        diary_date_from = diary_date_from or period_from
        diary_date_to = diary_date_to or period_to
        family_diary_date_from = family_diary_date_from or period_from
        family_diary_date_to = family_diary_date_to or period_to
        therapy_diary_date_from = therapy_diary_date_from or period_from
        therapy_diary_date_to = therapy_diary_date_to or period_to
        kanban_date_from = kanban_date_from or period_from
        kanban_date_to = kanban_date_to or period_to
        if period_from and not diary_summary_since:
            diary_summary_since = period_from[:10]

        def _in_period(col):
            conds = []
            if p_from:
                conds.append(col >= p_from)
            if p_to:
                conds.append(col <= p_to)
            return conds

        # Determine which sections to include (None = all)
        include_all = not sources
        include_student = include_all or "student" in sources
        include_school = include_all or "school" in sources
        include_teacher = include_all or "teacher" in sources
        include_case_study = include_all or "case_study" in sources
        # Os diários (escolar, familiar, terapia) deixaram de ser entrada da IA: só os
        # Resumos Diários e os relatórios de habilidades BNCC entram no contexto.
        include_diary = include_family_diary = include_therapy_diary = False
        include_pdi = include_all or "pdi" in sources
        include_generated_pei = include_all or "generated_pei" in sources
        include_kanban_progress = include_all or "kanban_progress" in sources
        include_diary_summary = include_all or "diary_summary" in sources
        include_skill_report = include_all or "skill_report" in sources
        include_functional_profile = include_all or "functional_profile" in sources
        # Anexos (PDFs já anonimizados) só entram quando pedidos de forma explícita: nunca no "todas as fontes".
        include_documents = bool(sources) and "student_documents" in sources

        async with self._db.session() as session:
            # ── Student ──────────────────────────────────────────────────────
            # Always fetch the student row (needed for deanon map and school_id)
            student_row = await session.get(Student, student_id)
            if not student_row:
                return ("Aluno não encontrado.", {})

            student_dict = {
                "id": student_row.id,
                "school_id": student_row.school_id,
                "name": student_row.name,
                "age": student_row.age,
                "grade": student_row.grade,
                "class_name": student_row.class_name,
                "diagnosis": student_row.diagnosis,
            }

            student_anon: dict = {}
            if include_student:
                if student_row.anonymized_data:
                    student_anon = json.loads(student_row.anonymized_data)
                else:
                    student_anon = anon_student(student_dict)

            # ── School ───────────────────────────────────────────────────────
            school_dict = None
            school_anon: dict = {}
            # Escola e docentes entram SEMPRE no mapa ID -> nome, mesmo sem a fonte marcada: o identificador deles pode
            # aparecer no pré-cadastro, nos diários ou na regra do chat/PEI, e precisa voltar como nome na resposta
            # (e o nome precisa virar ID no histórico). A fonte marcada decide só o que vai no contexto.
            if student_row.school_id:
                school_row = await session.get(School, student_row.school_id)
                if school_row:
                    school_dict = {"id": school_row.id, "name": school_row.name,
                                   "institution_type": school_row.institution_type}
                    if include_school:
                        school_anon = anon_school(school_dict)

            # ── Linked teachers ──────────────────────────────────────────────
            teacher_dicts: list[dict] = []
            teachers_anon: list[dict] = []
            links_result = await session.execute(
                select(TeacherStudentLink)
                .options(selectinload(TeacherStudentLink.teacher))
                .where(TeacherStudentLink.student_id == student_id,
                       TeacherStudentLink.deleted == False)
            )
            for link in links_result.scalars().all():
                t = link.teacher
                if t:
                    td = {"id": t.id, "name": t.name, "school_id": t.school_id,
                          "specialization": t.specialization}
                    teacher_dicts.append(td)
                    if include_teacher:
                        teachers_anon.append(anon_teacher(td))

            # ── Estudo de caso (respostas de questionário, anonimizadas) ────────
            # As respostas do formulário de estudo de caso enriquecem o contexto
            # do PEI/Chat além dos campos estruturados do aluno (ex.: perfil
            # sensorial, comunicação, rotina) — antes só entravam via RAG.
            case_study_anon: dict = {}
            if include_case_study:
                case_result = await session.execute(
                    select(CaseStudySubmission)
                    .where(
                        CaseStudySubmission.student_id == student_id,
                        CaseStudySubmission.deleted == False,
                    )
                    .order_by(CaseStudySubmission.submitted_at.desc())
                    .limit(1)
                )
                case_row = case_result.scalars().first()
                if case_row:
                    case_study_anon = anon_case_study({
                        "student_id": case_row.student_id,
                        "submitted_at": case_row.submitted_at.isoformat() if case_row.submitted_at else "",
                        "answers": case_row.answers or {},
                    })

            # ── Recent diary entries ─────────────────────────────────────────
            school_id = student_row.school_id or ""
            diary_anon_list: list[dict] = []
            if include_diary:
                diary_filters = [
                    DiaryEntry.student_id == student_id,
                    DiaryEntry.deleted == False,
                ]
                if diary_date_from:
                    diary_filters.append(DiaryEntry.diary_date >= date_type.fromisoformat(diary_date_from))
                if diary_date_to:
                    diary_filters.append(DiaryEntry.diary_date <= date_type.fromisoformat(diary_date_to))
                diary_result = await session.execute(
                    select(DiaryEntry)
                    .where(*diary_filters)
                    .order_by(DiaryEntry.diary_date.desc())
                    .limit(diary_limit)
                )
                diary_rows = diary_result.scalars().all()

                for e in diary_rows:
                    if e.anonymized_data:
                        d = json.loads(e.anonymized_data)
                        d["school_id"] = school_id
                    else:
                        entry_dict = {
                            "student_id": e.student_id,
                            "diary_date": str(e.diary_date) if e.diary_date else "",
                            "presence": e.presence,
                            "teacher_attention": e.teacher_attention,
                            "followed_agreements": e.followed_agreements,
                            "activity_interest": e.activity_interest,
                            "had_lunch": e.had_lunch,
                            "participated_in_play": e.participated_in_play,
                            "completed_activities": e.completed_activities,
                            "bathroom_use": e.bathroom_use,
                            "open_observation": e.open_observation,
                            "absence_reason": e.absence_reason,
                        }
                        entry_dict["custom_answers"], entry_dict["question_labels"] = parse_custom_answers(e.custom_answers)
                        d = anon_diary_entry(entry_dict, school_id=school_id)
                    # Enrich with persisted normalized observation when available
                    if e.normalized_observation:
                        try:
                            d["observacoes_normalizadas"] = json.loads(e.normalized_observation)
                        except Exception:
                            pass
                    diary_anon_list.append(d)

            # ── Diário familiar (pais) ───────────────────────────────────────
            family_diary_list: list[dict] = []
            if include_family_diary:
                fam_filters = [
                    DiaryEntry.student_id == student_id,
                    DiaryEntry.deleted == False,
                    DiaryEntry.source == "family",
                ]
                if family_diary_date_from:
                    fam_filters.append(DiaryEntry.diary_date >= date_type.fromisoformat(family_diary_date_from))
                if family_diary_date_to:
                    fam_filters.append(DiaryEntry.diary_date <= date_type.fromisoformat(family_diary_date_to))
                fam_result = await session.execute(
                    select(DiaryEntry).where(*fam_filters)
                    .order_by(DiaryEntry.diary_date.desc())
                    .limit(diary_limit)
                )
                for e in fam_result.scalars().all():
                    d = {"diary_date": str(e.diary_date) if e.diary_date else "",
                         "source": "family",
                         "presence": e.presence or ""}
                    if e.open_observation:
                        d["observacao"] = e.open_observation
                    if e.normalized_observation:
                        try:
                            import json as _json
                            d["observacoes_normalizadas"] = _json.loads(e.normalized_observation)
                        except Exception:
                            pass
                    family_diary_list.append(d)

            # ── Diário de terapia ────────────────────────────────────────────
            therapy_diary_list: list[dict] = []
            if include_therapy_diary:
                ther_filters = [
                    DiaryEntry.student_id == student_id,
                    DiaryEntry.deleted == False,
                    DiaryEntry.source == "therapy",
                ]
                if therapy_diary_date_from:
                    ther_filters.append(DiaryEntry.diary_date >= date_type.fromisoformat(therapy_diary_date_from))
                if therapy_diary_date_to:
                    ther_filters.append(DiaryEntry.diary_date <= date_type.fromisoformat(therapy_diary_date_to))
                ther_result = await session.execute(
                    select(DiaryEntry).where(*ther_filters)
                    .order_by(DiaryEntry.diary_date.desc())
                    .limit(diary_limit)
                )
                for e in ther_result.scalars().all():
                    d = {"diary_date": str(e.diary_date) if e.diary_date else "",
                         "source": "therapy",
                         "presence": e.presence or ""}
                    if e.open_observation:
                        d["observacao_sessao"] = e.open_observation
                    if e.normalized_observation:
                        try:
                            import json as _json
                            d["observacoes_normalizadas"] = _json.loads(e.normalized_observation)
                        except Exception:
                            pass
                    therapy_diary_list.append(d)

            # ── PDI ──────────────────────────────────────────────────────────
            pdi_anon_list: list[dict] = []
            if include_pdi:
                pdi_result = await session.execute(
                    select(Pdi)
                    .where(Pdi.student_id == student_id, Pdi.deleted == False)
                    .order_by(Pdi.updated_at.desc())
                    .limit(3)
                )
                for pdi_row in pdi_result.scalars().all():
                    # sem data de nascimento, turma nem diagnóstico livre (identificam a criança): só a categoria
                    pdi_anon_list.append({
                        "diagnostico": general_diagnosis(pdi_row.diagnosis, student_row.autism_support_level),
                    })

            # ── PEIs gerados anteriormente ───────────────────────────────────
            # Só metadados — NUNCA o pei_text, igual a PoC (app.py::_build_anonymized_
            # student_context, seção "PEIs anteriores"). Dois motivos: (1) um PEI salvo
            # já foi desanonimizado (tem nome real do aluno), reenviar o texto pra IA
            # vazaria PII que o resto do pipeline trabalha duro pra não expor; (2) um
            # PEI corrompido (ex.: por um loop de repetição do próprio Gemini) virava
            # contexto "envenenado" que realimentava e piorava a próxima geração —
            # causa raiz confirmada de PEIs de até 1,8M caracteres pra alunos com
            # histórico grande de diário.
            prev_pei_list: list[dict] = []
            if include_generated_pei:
                gpei_result = await session.execute(
                    select(GeneratedPei)
                    .where(GeneratedPei.student_id == student_id,
                           GeneratedPei.deleted == False,
                           *_in_period(func.date(GeneratedPei.generated_at)))
                    .order_by(GeneratedPei.generated_at.desc())
                    .limit(3)
                )
                for gp in gpei_result.scalars().all():
                    prev_pei_list.append({
                        "id": gp.id,
                        "generated_at": str(gp.generated_at),
                    })

            # ── Progresso do quadro Kanban de execução do PEI ──────────────────
            # Retroalimentação pedida pelo orientador: o que o professor marcou
            # como concluído/tentado em sala (e as observações que digitou) vira
            # contexto pro próximo PEI — "o que funcionou" deixa de ser um
            # improviso do professor e passa a constar no documento oficial.
            kanban_progress_list: list[dict] = []
            if include_kanban_progress:
                kanban_result = await session.execute(
                    select(PeiKanbanCard)
                    .where(PeiKanbanCard.student_id == student_id,
                           PeiKanbanCard.deleted == False)
                    .order_by(PeiKanbanCard.updated_at.desc())
                    .limit(30)
                )
                cards = kanban_result.scalars().all()
                skills = {}
                skill_ids = {c.skill_id for c in cards if c.skill_id}
                if skill_ids:
                    rows = await session.execute(
                        select(BnccSkill.id, BnccSkill.code, BnccSkill.area, BnccSkill.grade, BnccSkill.description)
                        .where(BnccSkill.id.in_(skill_ids)))
                    skills = {i: (c, a, g, d) for i, c, a, g, d in rows.all()}
                # lançamentos do diário de cada ação (data, o que foi feito, reação do aluno), dentro do período escolhido
                entries_by_card: dict[str, list[dict]] = {}
                if cards:
                    q = select(PeiKanbanEntry).where(PeiKanbanEntry.card_id.in_([c.id for c in cards]))
                    if kanban_date_from:
                        q = q.where(PeiKanbanEntry.entry_date >= date_type.fromisoformat(str(kanban_date_from)[:10]))
                    if kanban_date_to:
                        q = q.where(PeiKanbanEntry.entry_date <= date_type.fromisoformat(str(kanban_date_to)[:10]))
                    for e in (await session.execute(q.order_by(PeiKanbanEntry.entry_date.desc()))).scalars().all():
                        bucket = entries_by_card.setdefault(e.card_id, [])
                        if len(bucket) < 6:
                            bucket.append({"data": e.entry_date.isoformat(), "o_que_foi_feito": (e.text or "")[:600] or None,
                                           "reacao_aluno_1a5": e.reaction})
                if p_from or p_to:  # com período: só cards com lançamento ou atualização dentro dele
                    def _card_in_period(card):
                        if card.id in entries_by_card:
                            return True
                        d = card.updated_at.date() if card.updated_at else None
                        return bool(d) and (not p_from or d >= p_from) and (not p_to or d <= p_to)
                    cards = [c for c in cards if _card_in_period(c)]
                for card in cards:
                    code, area, grade, desc = skills.get(card.skill_id, (None, None, None, None))
                    kanban_progress_list.append({
                        "titulo": card.title,
                        "status": card.status,  # todo | doing | done | archived
                        "habilidade_bncc": {"codigo": code, "area": area, "ano": grade, "descricao": desc} if code else None,
                        "adaptacao": (card.adaptation or "")[:800] or None,
                        "observacao_professor": (card.description or "")[:1500] or None,
                        "reacao_aluno_1a5": card.reaction,
                        "lancamentos": entries_by_card.get(card.id) or None,
                    })

            # ── Relatórios de habilidades BNCC (JSON guardado pela tela Habilidades) ──
            skill_report_list: list[dict] = []
            if include_skill_report:
                report_result = await session.execute(
                    select(SkillReport)
                    .where(SkillReport.student_id == student_id, SkillReport.deleted == False,
                           *_in_period(func.date(SkillReport.created_at)))
                    .order_by(SkillReport.created_at.desc())
                    .limit(3)
                )
                for rep in report_result.scalars().all():
                    try:
                        skill_report_list.append({"title": rep.title, "content": json.loads(rep.content)})
                    except Exception:
                        continue

            # ── Anexos (PDFs): trechos já anonimizados na ingestão (mesmos ids do restante do contexto) ──
            document_blocks: list[tuple[str, str]] = []
            if include_documents:
                doc_rows = (await session.execute(
                    select(StudentDocument.caption, StudentDocument.original_filename, StudentDocumentChunk.content)
                    .join(StudentDocumentChunk, StudentDocumentChunk.document_id == StudentDocument.id)
                    .where(StudentDocument.student_id == student_id, StudentDocument.deleted == False,
                           StudentDocument.status == "ready")
                    .order_by(StudentDocument.created_at, StudentDocumentChunk.chunk_index)
                )).all()
                budget = DOCUMENT_CONTEXT_MAX_CHARS
                by_doc: dict[str, list[str]] = {}
                for caption, filename, content in doc_rows:
                    if budget <= 0:
                        break
                    piece = (content or "")[:budget]
                    budget -= len(piece)
                    by_doc.setdefault((caption or filename or "documento"), []).append(piece)
                document_blocks = [(title, "\n".join(parts)) for title, parts in by_doc.items()]

            # ── Perfil funcional mais recente ────────────────────────────────
            functional_profile_item: dict | None = None
            if include_functional_profile:
                fp_result = await session.execute(
                    select(FunctionalProfile)
                    .where(FunctionalProfile.student_id == student_id, FunctionalProfile.deleted == False,
                           *_in_period(func.coalesce(FunctionalProfile.period_end, func.date(FunctionalProfile.created_at))))
                    .order_by(func.coalesce(FunctionalProfile.period_end, func.date(FunctionalProfile.created_at)).desc(),
                              FunctionalProfile.created_at.desc())
                    .limit(1)
                )
                fp = fp_result.scalars().first()
                if fp:
                    try:
                        functional_profile_item = {
                            "meta": {"origin": fp.origin, "period_end": str(fp.period_end) if fp.period_end else None,
                                     "created_at": str(fp.created_at) if fp.created_at else None},
                            "content": json.loads(fp.content),
                        }
                    except Exception:
                        functional_profile_item = None

            # ── Resumos Diários salvos ───────────────────────────────────────
            # O chat que gera o Resumo Diário (diary_summary_routes.py) não passa
            # pelo pipeline de anonimização — o texto salvo tem o nome real do
            # aluno. Reanonimiza (nome real → ID) antes de reenviar como contexto,
            # igual é feito para a memória curta do Chat.
            diary_summary_list: list[dict] = []
            if include_diary_summary:
                summary_filters = [DiarySummary.student_id == student_id, DiarySummary.deleted == False]
                if diary_summary_since:  # janela de tempo: fim do período do resumo (ou data de criação) a partir de `since`
                    summary_filters.append(func.coalesce(
                        DiarySummary.period_end, func.to_char(DiarySummary.created_at, "YYYY-MM-DD")) >= diary_summary_since)
                if period_to:
                    summary_filters.append(func.coalesce(
                        DiarySummary.period_start, func.to_char(DiarySummary.created_at, "YYYY-MM-DD")) <= period_to[:10])
                summary_result = await session.execute(
                    select(DiarySummary)
                    .where(*summary_filters)
                    .order_by(DiarySummary.created_at.desc())
                    .limit(20 if diary_summary_since else 5)
                )
                for sm in summary_result.scalars().all():
                    diary_summary_list.append({
                        "id": sm.id,
                        "period_start": sm.period_start,
                        "period_end": sm.period_end,
                        "created_at": str(sm.created_at) if sm.created_at else None,
                        "texto": sm.summary_text or "",
                    })

        # ── Cofre da requisição (pseudônimos; nada de nome nem id interno sai) ───
        async with self._db.session() as session:
            deanon_map = await load_pii_map(session, student_id)
        if diary_summary_list:
            for item in diary_summary_list:
                item["texto"] = reanonymize(item["texto"], deanon_map)
        skill_report_texts = [format_skill_report(r["title"], r["content"], deanon_map) for r in skill_report_list]
        if functional_profile_item:
            skill_report_texts.append(format_functional_profile(
                functional_profile_item["meta"], functional_profile_item["content"], lambda t: reanonymize(t, deanon_map)))

        # ── Generalização (anonimização): só o necessário, sem quase-identificadores ──
        # Sem turma, sem idade exata, sem diagnóstico detalhado (CID, laudo, médico), sem nome nem cidade da escola.
        if student_anon:
            student_anon = {
                "aluno": "[ALUNO]", "faixa_etaria": age_band(student_row.age),
                "ano_escolar": student_row.grade or "não informado",
                "diagnostico": general_diagnosis(student_row.diagnosis, student_row.autism_support_level),
            }
        if school_anon:
            school_anon = {"escola": "[ESCOLA]", "tipo": school_anon.get("institution_type") or "não informado"}
        if teachers_anon:
            teachers_anon = [{"docente": f"[DOCENTE_{i}]", "especialidade": t.get("specialization") or ""}
                             for i, t in enumerate(teachers_anon, 1)]

        # ── Assemble context string ───────────────────────────────────────────
        sections: list[str] = []

        if student_anon:
            sections.append("=== PRÉ-CADASTRO DO ALUNO (ANONIMIZADO) ===")
            sections.append(json.dumps(student_anon, ensure_ascii=False, indent=2))

        if school_anon:
            sections.append("=== ESCOLA (ANONIMIZADA) ===")
            sections.append(json.dumps(school_anon, ensure_ascii=False, indent=2))

        if teachers_anon:
            sections.append("=== DOCENTES VINCULADOS (ANONIMIZADOS) ===")
            sections.append(json.dumps(teachers_anon, ensure_ascii=False, indent=2))

        if case_study_anon.get("answers"):
            sections.append("=== ESTUDO DE CASO — respostas do questionário (ANONIMIZADO) ===")
            sections.append(json.dumps(case_study_anon, ensure_ascii=False, indent=2))

        if diary_anon_list:
            sections.append(f"=== DIÁRIO ESCOLAR (últimas {len(diary_anon_list)} entradas, ANONIMIZADO) ===")
            sections.append(json.dumps(diary_anon_list, ensure_ascii=False, indent=2))

        if family_diary_list:
            sections.append(f"=== DIÁRIO FAMILIAR — registros dos pais/responsáveis (últimas {len(family_diary_list)} entradas) ===")
            sections.append(json.dumps(family_diary_list, ensure_ascii=False, indent=2))

        if therapy_diary_list:
            sections.append(f"=== DIÁRIO TERAPÊUTICO — sessões de terapia (últimas {len(therapy_diary_list)} entradas) ===")
            sections.append(json.dumps(therapy_diary_list, ensure_ascii=False, indent=2))

        if pdi_anon_list:
            sections.append("=== PDI (Plano de Desenvolvimento Individual) ===")
            sections.append(json.dumps(pdi_anon_list, ensure_ascii=False, indent=2))

        if prev_pei_list:
            sections.append(
                f"=== PEIs GERADOS ANTERIORMENTE (últimos {len(prev_pei_list)} — apenas metadados, "
                "sem o texto completo) ==="
            )
            sections.append(json.dumps(prev_pei_list, ensure_ascii=False, indent=2))

        if kanban_progress_list:
            sections.append(
                f"=== PROGRESSO DE EXECUÇÃO DO PEI (quadro Kanban, {len(kanban_progress_list)} "
                "cards mais recentes atualizados pelo professor) ==="
            )
            sections.append(json.dumps(kanban_progress_list, ensure_ascii=False, indent=2))

        if diary_summary_list:
            sections.append(
                f"=== RESUMOS DIÁRIOS SALVOS (últimos {len(diary_summary_list)}, gerados anteriormente "
                "pela equipe a partir dos diários) ==="
            )
            sections.append(json.dumps(diary_summary_list, ensure_ascii=False, indent=2))

        for text in skill_report_texts:
            sections.append(text)

        for title, body in document_blocks:
            sections.append(f"=== DOCUMENTO ANEXO (texto anonimizado): {title} ===")
            sections.append(body)

        # Tudo o que vai para a IA passa pelo cofre: ids internos e nomes viram pseudônimos, e dados pessoais
        # soltos em texto livre (observações, diários, resumos, anexos) viram marcadores.
        context_str = deanon_map.scrub("\n\n".join(sections))
        return context_str, deanon_map

    async def vault(self, student_id: str) -> PiiMap:
        """Só o cofre do aluno, para quem monta o pedido sem o contexto completo (ex.: resumo de diário, embeddings)."""
        async with self._db.session() as session:
            return await load_pii_map(session, student_id)
