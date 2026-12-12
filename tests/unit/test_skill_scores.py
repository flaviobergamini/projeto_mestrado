"""Estrelas pela IA: só habilidades enviadas, de 1 a 5 e com justificativa; ano do aluno é obrigatório."""
import asyncio

from core.kernel.container import Container  # noqa: F401  (evita import circular)
from core.use_case.bncc.generate_skill_scores_use_case import GenerateSkillScoresUseCase, student_year


class Students:
    def __init__(self, grade):
        self.grade = grade

    async def get_by_id(self, sid):
        return {"id": sid, "grade": self.grade}


class Repo:
    def __init__(self):
        self.applied, self.max_grade = None, None

    async def ai_score_targets(self, sid, max_grade):
        self.max_grade = max_grade
        return [{"skill_id": "k1", "code": "EF02LP01", "grade": "2º ano", "area": "LP", "description": "d", "score": 0},
                {"skill_id": "k2", "code": "EI03EO01", "grade": "Infantil", "area": "EO", "description": "d", "score": 2}]

    async def exclude_from_ai(self, sid, skill_ids):
        self.excluded = skill_ids

    async def apply_ai_scores(self, sid, picks, user):
        self.applied = picks
        return {p["skill_id"] for p in picks}


class Ai:
    def __init__(self, raw):
        self.raw, self.prompt = raw, None

    async def build_context(self, sid, sources, **kw):
        self.sources = sources
        return "ctx Kauã", {"Kauã": "ALUNO_1"}

    def reanonymize(self, t, m):
        return t.replace("Kauã", "ALUNO_1")

    def deanonymize(self, t, m):
        return t.replace("ALUNO_1", "Kauã")

    async def generate_json(self, op, system, prompt, uid):
        self.calls = getattr(self, "calls", 0) + 1
        if self.prompt is None:
            self.prompt = prompt
        self.last_prompt = prompt
        raw = self.raw
        return raw.pop(0) if isinstance(raw, list) else raw


class Prompts:
    async def get(self, scope):
        return scope


class Settings:
    async def get(self, key, default):
        return default


def test_student_year():
    assert student_year("2° ANO DO FUNDAMENTAL I") == 2 and student_year("2° ANO DO INFANTIL") == 0 and student_year("") is None


def test_only_valid_justified_scores_are_applied_up_to_the_student_year():
    repo, ai = Repo(), Ai({"scores": [
        {"code": "EF02LP01", "stars": 3, "justification": "ALUNO_1 lê palavras"},
        {"code": "EI03EO01", "stars": 4, "justification": ""},          # sem justificativa: não vale
        {"code": "XX", "stars": 2, "justification": "inventado"},
        {"code": "EF02LP01", "stars": 5, "justification": "repetido"}]})
    res = asyncio.run(GenerateSkillScoresUseCase(repo, Students("2° ANO DO FUNDAMENTAL I"), ai, Prompts(), Settings()).execute("s1", {"user_id": "u"}))
    assert res.is_ok and repo.max_grade == 2
    assert repo.applied == [{"skill_id": "k1", "stars": 3, "justification": "Kauã lê palavras"}]
    assert "Kauã" not in ai.prompt and set(ai.sources) == {"student", "case_study", "functional_profile", "kanban_progress", "diary_summary"}


def test_requires_student_grade():
    res = asyncio.run(GenerateSkillScoresUseCase(Repo(), Students(None), Ai({}), Prompts(), Settings()).execute("s1", {}))
    assert res.is_bad_request


def test_results_cover_every_skill_and_retry_asks_only_the_missing_ones():
    repo = Repo()
    ai = Ai([{"scores": [{"code": "EF02LP01", "stars": 2, "justification": "ALUNO_1 reconhece letras"}]},
             {"scores": [{"code": "EI03EO01", "stars": 0, "justification": "sem registros de interação"}]}])
    res = asyncio.run(GenerateSkillScoresUseCase(repo, Students("2° ANO DO FUNDAMENTAL I"), ai, Prompts(), Settings()).execute("s1", {"user_id": "u"}))
    assert res.is_ok and ai.calls == 2
    assert "EI03EO01" in ai.last_prompt and "EF02LP01" not in ai.last_prompt  # 2ª chamada só com a que faltou
    by = {r["code"]: r for r in res.value["results"]}
    assert by["EF02LP01"]["status"] == "filled" and by["EF02LP01"]["justification"] == "Kauã reconhece letras"
    assert by["EI03EO01"]["status"] == "no_evidence" and res.value["filled"] == 1 and res.value["evaluated"] == 2
    assert repo.excluded == ["k2"]  # sem estrela da IA: desmarca "Trabalhar com a IA"
