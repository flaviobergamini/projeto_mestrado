"""Use cases do perfil funcional."""
import logging
from typing import Optional
from core.constants.ai_sources import resolve_sources, settings_key
from core.constants.functional_profile import DOMAINS, LEVEL_SCALE, DEFAULT_SOURCES, SETTINGS_KEY, INTERVAL_OPTIONS, DEFAULT_SETTINGS
from core.kernel.result import Result
from core.interfaces.i_ai_gateway import IAiGateway
from core.interfaces.i_bncc_repository import IBnccRepository
from core.interfaces.i_functional_profile_repository import IFunctionalProfileRepository, ProfileError
from core.interfaces.i_prompt_provider import IPromptProvider
from core.interfaces.i_report_pdf_generator import IReportPdfGenerator
from core.interfaces.i_student_reader import IStudentReader
from core.services.functional_profile_content import normalize_content, map_strings
from core.services.semester import same_period
from datetime import date

logger = logging.getLogger(__name__)

NOT_FOUND = "Perfil não encontrado"


class ListFunctionalDomainsUseCase:
    async def execute(self) -> Result:
        return Result.ok({"domains": [{"key": k, "label": v} for k, v in DOMAINS], "scale": LEVEL_SCALE})


async def interval_months(settings) -> int:
    saved = await settings.get(SETTINGS_KEY, DEFAULT_SETTINGS) if settings else DEFAULT_SETTINGS
    months = saved.get("interval_months")
    return months if months in INTERVAL_OPTIONS else DEFAULT_SETTINGS["interval_months"]


class FunctionalProfileSettingsUseCase:
    def __init__(self, settings) -> None:
        self.settings = settings

    async def get(self) -> Result:
        return Result.ok({"interval_months": await interval_months(self.settings), "options": list(INTERVAL_OPTIONS)})

    async def set(self, months: int) -> Result:
        if months not in INTERVAL_OPTIONS:
            return Result.bad_request("Intervalo inválido.")
        await self.settings.set(SETTINGS_KEY, {"interval_months": months})
        return await self.get()


class GenerateFunctionalProfileUseCase:
    """Gera o perfil funcional com IA a partir do contexto anonimizado do aluno."""

    def __init__(self, repository: IFunctionalProfileRepository, students: IStudentReader,
                 bncc: IBnccRepository, ai: IAiGateway, prompts: IPromptProvider, settings=None) -> None:
        self.settings = settings
        self.prompts = prompts
        self.repository = repository
        self.students = students
        self.bncc = bncc
        self.ai = ai

    async def execute(self, student_id: str, user: dict, sources: Optional[list[str]] = None,
                      period_start: Optional[str] = None, period_end: Optional[str] = None,
                      notes: Optional[str] = None) -> Result:
        student = await self.students.get_by_id(student_id)
        if not student:
            return Result.not_found("Aluno não encontrado.")

        # Só uma geração por período por aluno (padrão: semestre; o admin ajusta); apagar o perfil libera outra.
        months = await interval_months(self.settings)
        already = [p for p in await self.repository.list_for_student(student_id)
                   if p.get("origin") == "ai" and same_period(p.get("created_at"), date.today(), months)]
        if already:
            period = {1: "neste mês", 6: "neste semestre", 12: "neste ano"}.get(months, f"neste período de {months} meses")
            return Result.bad_request(
                f"Já existe um perfil funcional gerado {period} para este aluno. "
                "Para gerar outro, apague o existente."
            )

        # O perfil funcional nunca usa a si mesmo como fonte; o pré-cadastro dos docentes não entra.
        if not sources and self.settings:
            sources = resolve_sources("functional_profile", (await self.settings.get(settings_key("functional_profile"), {})).get("sources"))
        chosen = [s for s in (sources or DEFAULT_SOURCES) if s not in ("functional_profile", "teacher")] or DEFAULT_SOURCES
        context, name_map = await self.ai.build_context(
            student_id, chosen,
            kanban_date_from=str(period_start) if period_start else None, kanban_date_to=str(period_end) if period_end else None,
        )
        prompt = self._prompt(student_id, student.get("school_id"), context, period_start, period_end, notes)
        prompt = self.ai.reanonymize(prompt, name_map)  # orientações digitadas também passam pelo cofre

        raw: dict = {}
        last_error = ""
        system_instruction = await self.prompts.get("functional_profile")
        for attempt in range(2):
            attempt_prompt = prompt if attempt == 0 else (
                prompt + "\n\nATENÇÃO: sua resposta anterior não era um JSON válido. Responda apenas com o objeto JSON."
            )
            try:
                raw = await self.ai.generate_json(
                    "functional_profile_generation", system_instruction, attempt_prompt, user.get("user_id"),
                    with_bncc_catalog="bncc_catalog" in chosen, student_id=student_id,
                )
                break
            except ValueError as e:
                last_error = str(e)
                logger.warning("Perfil funcional: JSON inválido (aluno %s, tentativa %d): %s", student_id, attempt + 1, e)
        else:
            return Result.err(f"A IA não devolveu um perfil válido ({last_error}). Tente novamente.")

        # Desanonimiza (ID → nome real) cada texto do perfil, como é feito no PEI.
        content = map_strings(normalize_content(raw), lambda s: self.ai.deanonymize(s, name_map))
        # Anti-alucinação: só ficam referências a códigos que realmente existem no catálogo.
        valid_codes = set(await self.bncc.list_codes())
        for d in content["domains"]:
            d["bncc_references"] = [c for c in d["bncc_references"] if c in valid_codes]
        try:
            return Result.ok(await self.repository.create(
                student_id, content, "ai", user, period_start=period_start, period_end=period_end, sources=chosen,
            ))
        except ProfileError as e:
            return Result.bad_request(str(e))

    @staticmethod
    def _prompt(student_id: str, school_id: Optional[str], context: str, period_start: Optional[str],
                period_end: Optional[str], notes: Optional[str]) -> str:
        period = ""
        if period_start or period_end:
            period = f"\nPeríodo de referência do perfil: {period_start or '?'} a {period_end or '?'}."
        extra = f"\nOrientações do avaliador: {notes.strip()}" if notes and notes.strip() else ""
        return (
            "DADOS DO ALUNO (ANONIMIZADOS) — ao citar o aluno ou a escola, use EXATAMENTE os pseudônimos abaixo:\n"
            f"- Aluno: [ALUNO]\n- Escola: {'[ESCOLA]' if school_id else '(não informada)'}{period}{extra}\n\n"
            f"=== CONTEXTO DO ALUNO (ANONIMIZADO) ===\n{context}\n\n"
            "Elabore agora o perfil funcional em JSON."
        )


class CreateManualProfileUseCase:
    def __init__(self, repository: IFunctionalProfileRepository) -> None:
        self.repository = repository

    async def execute(self, student_id: Optional[str], content: Optional[dict], user: dict, title: Optional[str],
                      period_start: Optional[str], period_end: Optional[str]) -> Result:
        if not student_id:
            return Result.bad_request("Informe o aluno.")
        try:
            return Result.ok(await self.repository.create(
                student_id, content or {}, "manual", user, title=title,
                period_start=period_start, period_end=period_end,
            ))
        except ProfileError as e:
            return Result.bad_request(str(e))


class ListStudentProfilesUseCase:
    def __init__(self, repository: IFunctionalProfileRepository) -> None:
        self.repository = repository

    async def execute(self, student_id: str) -> Result:
        return Result.ok(await self.repository.list_for_student(student_id))


class GetProfileEvolutionUseCase:
    def __init__(self, repository: IFunctionalProfileRepository) -> None:
        self.repository = repository

    async def execute(self, student_id: str) -> Result:
        return Result.ok(await self.repository.evolution(student_id))


class GetProfileUseCase:
    def __init__(self, repository: IFunctionalProfileRepository) -> None:
        self.repository = repository

    async def execute(self, profile_id: str) -> Result:
        profile = await self.repository.get(profile_id)
        return Result.ok(profile) if profile else Result.not_found(NOT_FOUND)


class RenderProfilePdfUseCase:
    def __init__(self, repository: IFunctionalProfileRepository, students: IStudentReader, pdf: IReportPdfGenerator) -> None:
        self.repository, self.students, self.pdf = repository, students, pdf

    async def execute(self, student_id: str, profile_id: str) -> Result:
        profile = await self.repository.get(profile_id)
        if not profile or profile.get("student_id") != student_id:  # o perfil precisa ser do aluno do caminho (escopo)
            return Result.not_found(NOT_FOUND)
        student = await self.students.get_by_id(student_id)
        if not student:
            return Result.not_found("Aluno não encontrado.")
        return Result.ok(self.pdf.functional_profile(profile, student.get("name") or ""))


class UpdateProfileUseCase:
    def __init__(self, repository: IFunctionalProfileRepository) -> None:
        self.repository = repository

    async def execute(self, profile_id: str, content: Optional[dict], user: dict, title: Optional[str],
                      period_start: Optional[str], period_end: Optional[str], fields_set: set) -> Result:
        try:
            updated = await self.repository.update(
                profile_id, content, user, title=title, period_start=period_start,
                period_end=period_end, fields_set=fields_set,
            )
        except ProfileError as e:
            return Result.bad_request(str(e))
        return Result.ok(updated) if updated else Result.not_found(NOT_FOUND)


class DeleteProfileUseCase:
    def __init__(self, repository: IFunctionalProfileRepository) -> None:
        self.repository = repository

    async def execute(self, profile_id: str) -> Result:
        return Result.ok(True) if await self.repository.delete(profile_id) else Result.not_found(NOT_FOUND)
