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

    async def apply_ai_scores(self, sid, picks, user):
        self.applied = picks
        return len(picks)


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
        self.prompt = prompt
        return self.raw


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
    assert "Kauã" not in ai.prompt and set(ai.sources) == {"student", "functional_profile", "kanban_progress", "diary_summary"}


def test_requires_student_grade():
    res = asyncio.run(GenerateSkillScoresUseCase(Repo(), Students(None), Ai({}), Prompts(), Settings()).execute("s1", {}))
    assert res.is_bad_request
