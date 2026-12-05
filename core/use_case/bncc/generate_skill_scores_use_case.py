"""IA sugere as estrelas das habilidades a partir do contexto do aluno; o professor revisa e confirma.
As notas da IA ficam NÃO confirmadas (azuis na tela) e só vão para as relações depois da confirmação."""
import logging
import re
from datetime import date, timedelta
from typing import Optional

from core.kernel.result import Result
from core.use_case.skill_plan.prompts import SKILL_PLAN_SETTINGS_KEY, DEFAULT_SKILL_PLAN_SETTINGS, resolve_round1_settings

logger = logging.getLogger(__name__)

SOURCES = ["student", "functional_profile", "kanban_progress", "diary_summary"]


def student_year(grade: Optional[str]) -> Optional[int]:
    """'2° ANO DO FUNDAMENTAL I' -> 2; qualquer ano do Infantil -> 0; sem informação -> None."""
    text = (grade or "").strip().lower()
    if not text:
        return None
    if "infantil" in text:
        return 0
    m = re.search(r"(\d+)", text)
    return int(m.group(1)) if m else None


class GenerateSkillScoresUseCase:
    def __init__(self, repository, students, ai, prompts, settings) -> None:
        self.repository, self.students, self.ai, self.prompts, self.settings = repository, students, ai, prompts, settings

    async def build_request(self, student_id: str) -> Result:
        student = await self.students.get_by_id(student_id)
        if not student:
            return Result.not_found("Aluno não encontrado.")
        year = student_year(student.get("grade"))
        if year is None:
            return Result.bad_request("Informe o ano escolar do aluno no cadastro: a IA só avalia habilidades até esse ano.")
        targets = await self.repository.ai_score_targets(student_id, year)
        if not targets:
            return Result.bad_request("Não há habilidades para a IA avaliar: marque 'Trabalhar com a IA' em habilidades sem estrela, até o ano do aluno.")
        cfg = resolve_round1_settings(await self.settings.get(SKILL_PLAN_SETTINGS_KEY, DEFAULT_SKILL_PLAN_SETTINGS))
        since = (date.today() - timedelta(days=30 * cfg["diary_summary_months"])).isoformat()
        context, name_map = await self.ai.build_context(student_id, SOURCES, diary_summary_since=since)
        listing = "\n".join(f"- {t['code']} ({t['grade']}, {t['area']}): {t['description']}" for t in targets)
        prompt = self.ai.reanonymize(
            f"ID do aluno (anonimizado): {student_id}\n\n=== CONTEXTO ===\n{context}\n\n"
            f"=== HABILIDADES QUE PODEM SER AVALIADAS ===\n{listing}\n\nGere o JSON.", name_map)
        system = await self.prompts.get("skill_scores")
        return Result.ok({"system": system, "prompt": prompt, "name_map": name_map, "targets": targets, "sources": SOURCES})

    async def preview(self, student_id: str) -> Result:
        built = await self.build_request(student_id)
        if not built.is_ok:
            return built
        v = built.value
        return Result.ok({"system": v["system"], "prompt": v["prompt"], "sources": v["sources"], "skills": len(v["targets"])})

    async def execute(self, student_id: str, user: dict) -> Result:
        built = await self.build_request(student_id)
        if not built.is_ok:
            return built
        v = built.value
        raw = None
        for attempt in (1, 2):
            try:
                raw = await self.ai.generate_json("skill_scores", v["system"], v["prompt"], user.get("user_id"))
                break
            except ValueError as e:
                logger.warning("Estrelas por IA: JSON inválido (aluno %s, tentativa %s): %s", student_id, attempt, e)
                if attempt == 2:
                    return Result.err(f"A IA não devolveu JSON válido ({e}). Tente novamente.")
        by_code = {t["code"]: t for t in v["targets"]}
        picks, seen = [], set()
        for item in [i for i in (raw.get("scores") or []) if isinstance(i, dict)]:
            target = by_code.get(str(item.get("code") or "").strip())  # anti-alucinação: só habilidades enviadas
            try:
                stars = int(item.get("stars"))
            except (TypeError, ValueError):
                continue
            justification = self.ai.deanonymize(str(item.get("justification") or ""), v["name_map"]).strip()
            if not target or target["skill_id"] in seen or not 1 <= stars <= 5 or not justification:
                continue  # sem justificativa, a nota da IA não vale
            seen.add(target["skill_id"])
            picks.append({"skill_id": target["skill_id"], "stars": stars, "justification": justification[:2000]})
        filled = await self.repository.apply_ai_scores(student_id, picks, user) if picks else 0
        return Result.ok({"filled": filled, "evaluated": len(v["targets"])})
