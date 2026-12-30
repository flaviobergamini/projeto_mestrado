"""IA sugere as estrelas das habilidades a partir do contexto do aluno; o professor revisa e confirma.
As notas da IA ficam NÃO confirmadas (azuis na tela) e só vão para as relações depois da confirmação."""
import logging
import re
from datetime import date, timedelta
from typing import Optional

from core.kernel.result import Result
from core.use_case.skill_plan.prompts import SKILL_PLAN_SETTINGS_KEY, DEFAULT_SKILL_PLAN_SETTINGS, resolve_round1_settings

logger = logging.getLogger(__name__)

from core.constants.ai_sources import resolve_sources, settings_key

SOURCES = ["student", "case_study", "functional_profile", "kanban_progress", "diary_summary"]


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
    def __init__(self, repository, students, ai, prompts, settings, safeguards=None) -> None:
        self.safeguards = safeguards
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
        sources = resolve_sources("skill_scores", (await self.settings.get(settings_key("skill_scores"), {})).get("sources"))
        context, name_map = await self.ai.build_context(student_id, sources, diary_summary_since=since)
        listing = "\n".join(f"- {t['code']} ({t['grade']}, {t['area']}): {t['description']}" for t in targets)
        prompt = self.ai.reanonymize(
            f"Aluno: [ALUNO]\n\n=== CONTEXTO ===\n{context}\n\n"
            f"=== HABILIDADES QUE PODEM SER AVALIADAS ===\n{listing}\n\nGere o JSON.", name_map)
        system = await self.prompts.get("skill_scores")
        return Result.ok({"system": system, "prompt": prompt, "name_map": name_map, "targets": targets, "sources": sources,
                          "context": context})

    def _listing_prompt(self, v: dict, targets: list[dict]) -> str:
        listing = "\n".join(f"- {t['code']} ({t['grade']}, {t['area']}): {t['description']}" for t in targets)
        return self.ai.reanonymize(
            f"Aluno: [ALUNO]\n\n=== CONTEXTO ===\n{v['context']}\n\n"
            f"=== HABILIDADES QUE PODEM SER AVALIADAS ===\n{listing}\n\nGere o JSON.", v["name_map"])

    async def _ask(self, student_id: str, v: dict, prompt: str, user: dict) -> list[dict]:
        for attempt in (1, 2):
            try:
                raw = await self.ai.generate_json("skill_scores", v["system"], prompt, user.get("user_id"))
                return [i for i in (raw.get("scores") or []) if isinstance(i, dict)]
            except ValueError as e:
                logger.warning("Estrelas por IA: JSON inválido (aluno %s, tentativa %s): %s", student_id, attempt, e)
                if attempt == 2:
                    raise
        return []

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
        by_code = {t["code"]: t for t in v["targets"]}
        answers: dict[str, dict] = {}  # código -> resposta da IA (primeira válida)
        unknown: set[str] = set()  # códigos que a IA devolveu sem terem sido enviados

        def collect(items: list[dict]) -> None:
            for item in items:
                code = str(item.get("code") or "").strip()
                if code in by_code and code not in answers:  # anti-alucinação: só habilidades enviadas
                    answers[code] = item
                elif code not in by_code:
                    unknown.add(code)

        try:
            collect(await self._ask(student_id, v, v["prompt"], user))
            missing = [t for t in v["targets"] if t["code"] not in answers]
            if missing:  # a IA pulou habilidades: pergunta de novo só por elas
                logger.info("Estrelas por IA: %s habilidade(s) sem resposta, nova tentativa", len(missing))
                collect(await self._ask(student_id, v, self._listing_prompt(v, missing), user))
        except ValueError as e:
            return Result.err(f"A IA não devolveu JSON válido ({e}). Tente novamente.")

        picks, results = [], []
        for t in v["targets"]:
            item = answers.get(t["code"])
            base = {"skill_id": t["skill_id"], "code": t["code"], "grade": t["grade"], "description": t["description"]}
            if item is None:
                results.append({**base, "stars": 0, "status": "not_returned",
                                "justification": "A IA não respondeu esta habilidade."})
                continue
            try:
                stars = int(item.get("stars"))
            except (TypeError, ValueError):
                stars = -1
            justification = self.ai.deanonymize(str(item.get("justification") or ""), v["name_map"]).strip()[:2000]
            if stars == 0:
                results.append({**base, "stars": 0, "status": "no_evidence", "justification": justification})
            elif not 1 <= stars <= 5 or not justification:  # sem justificativa, a nota da IA não vale
                results.append({**base, "stars": 0, "status": "invalid",
                                "justification": justification or "Resposta da IA sem nota válida ou sem justificativa."})
            else:
                picks.append({"skill_id": t["skill_id"], "stars": stars, "justification": justification})
                results.append({**base, "stars": stars, "status": "filled", "justification": justification})
        applied = await self.repository.apply_ai_scores(student_id, picks, user) if picks else set()
        for r in results:  # confirmada/alterada pelo professor enquanto a IA rodava: não foi gravada
            if r["status"] == "filled" and r["skill_id"] not in applied:
                r["status"] = "skipped"
        unscored = [r["skill_id"] for r in results if r["status"] in ("no_evidence", "invalid", "not_returned")]
        if unscored:  # sem estrela da IA: desmarca "Trabalhar com a IA" (o motivo fica na Análise da IA)
            await self.repository.exclude_from_ai(student_id, unscored)
        if self.safeguards:
            await self.safeguards.record("skill_scores", "unknown_code_discarded", len(unknown))
            for status, event in (("filled", "rating_suggested"), ("no_evidence", "rating_no_evidence"),
                                  ("invalid", "rating_rejected"), ("not_returned", "rating_not_returned"),
                                  ("skipped", "existing_rating_preserved")):
                await self.safeguards.record("skill_scores", event, sum(r["status"] == status for r in results))
        return Result.ok({"filled": len(applied), "evaluated": len(v["targets"]), "results": results,
                          "system": v["system"], "prompt": v["prompt"]})
