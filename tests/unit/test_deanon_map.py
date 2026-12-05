"""Anonimização: nada que identifique alguém sai para a IA (nem nome, nem id interno); a resposta volta com os nomes."""
import asyncio
from datetime import date
from types import SimpleNamespace

from core.kernel.container import Container  # noqa: F401  (evita import circular)
from core.services.document_anonymizer import scrub_patterns
from core.services.pii_vault import PiiMap, guardian_names
from infrastructure.services.anonymization_service import AnonymizationService, deanonymize, reanonymize

STUDENT_ID, SCHOOL_ID, TEACHER_ID = "11111111-aaaa-4bbb-8ccc-000000000001", "22222222-aaaa-4bbb-8ccc-000000000002", "33333333-aaaa-4bbb-8ccc-000000000003"
STUDENT = SimpleNamespace(id=STUDENT_ID, school_id=SCHOOL_ID, name="Ana Clara Souza", age=6, grade="1º ano", class_name="A",
                          diagnosis="TEA F84.0, laudo Dr. X", anonymized_data=None, autism_support_level="2", guardians='[{"name": "Marta Souza"}]', birth_date=date(2019, 3, 14))
SCHOOL = SimpleNamespace(id=SCHOOL_ID, name="Escola Sol Nascente", institution_type="municipal", municipality_id="m1")
CITY = SimpleNamespace(id="m1", name="Piranguinho")
TEACHER = SimpleNamespace(id=TEACHER_ID, name="Beatriz Lima", school_id=SCHOOL_ID, specialization="AEE")


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def scalars(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None


class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, model, key):
        return {"Student": STUDENT, "School": SCHOOL, "Municipality": CITY}.get(model.__name__)

    async def execute(self, query, *a):
        q = str(query)
        if "teacher_student_links" in q and "teachers.name" in q:   # cofre: (id, nome) dos docentes
            return _Result([(TEACHER_ID, TEACHER.name)])
        if "teacher_student_links" in q:                            # contexto: vínculos com o docente
            return _Result([SimpleNamespace(teacher=TEACHER)])
        if "parent_student_links" in q:
            return _Result(["Jorge Souza"])
        if "therapist_student_links" in q:
            return _Result(["Dra. Paula Reis"])
        return _Result([])


def test_nothing_identifying_goes_out_and_the_answer_comes_back_with_names():
    service = AnonymizationService(SimpleNamespace(session=_Session))
    context, vault = asyncio.run(service.build_context(STUDENT_ID, sources=["student", "school", "teacher"]))
    for secret in (STUDENT_ID, SCHOOL_ID, TEACHER_ID, "Ana", "Souza", "Sol Nascente", "Beatriz", "F84", "laudo", '"A"'):
        assert secret not in context, secret
    assert "6 a 7 anos" in context and "TEA, nível de suporte 2" in context  # generalizado, não apagado
    assert "[ALUNO]" in context and "[ESCOLA]" in context and "[DOCENTE_1]" in context
    answer = deanonymize("[ALUNO] estuda na [ESCOLA] com [DOCENTE_1]; responsável: [RESPONSAVEL_1].", vault)
    assert answer == "Ana Clara Souza estuda na Escola Sol Nascente com Beatriz Lima; responsável: Marta Souza."


def test_free_text_is_scrubbed_names_documents_and_addresses():
    vault = PiiMap(student=(STUDENT_ID, "Ana Clara Souza"), guardians=guardian_names('[{"name": "Marta Souza"}]'),
                   birth_date=date(2019, 3, 14))
    text = ("Ana chorou; a mãe Marta ligou do 35 99876-5432 (marta@ex.com). Mora na Rua das Flores, 123. "
            f"Nasceu em 14/03/2019. id {STUDENT_ID}. Brincou na rua com os colegas.")
    out = reanonymize(text, vault)
    for secret in ("Ana", "Marta", "99876", "marta@", "Flores", "14/03/2019", STUDENT_ID):
        assert secret not in out, secret
    assert "Brincou na rua com os colegas" in out  # frase comum não é confundida com endereço


def test_quasi_identifiers_are_generalized():
    vault = PiiMap(student=(STUDENT_ID, "Ana Clara Souza"), municipality="Piranguinho")
    out = vault.scrub("Em 2026-11-14 10:22 e 03/09/2026 foi a Pouso Alegre/MG; mora em Piranguinho.")
    for secret in ("2026-11-14", "03/09", "Pouso Alegre", "Piranguinho"):
        assert secret not in out, secret
    assert "11/2026" in out and "09/2026" in out and "[LOCAL]" in out and "[MUNICIPIO]" in out


def test_last_barrier_without_names():
    assert "123.456.789-09" not in scrub_patterns("CPF 123.456.789-09, tel (35) 3333-4444")


def test_every_prompt_is_in_the_anonymization_flowchart():
    from core.constants.ai_flows import FLOWS
    from core.constants.prompt_defaults import PROMPT_REGISTRY
    assert set(PROMPT_REGISTRY) - {f["scope"] for f in FLOWS} <= {"bncc_usage_rule"}  # trecho, não é uma chamada
