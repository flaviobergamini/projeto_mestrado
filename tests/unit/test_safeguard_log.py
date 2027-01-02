"""Contagem das proteções sobre a resposta da IA (números usados na avaliação)."""
import asyncio

import pytest

from core.kernel.container import Container  # noqa: F401  (evita import circular)
from core.use_case.bncc.generate_skill_scores_use_case import GenerateSkillScoresUseCase
from core.use_case.skill_relations.skill_relation_use_cases import GenerateRelationAdaptationsUseCase
from infrastructure.services.ai_gateway import AiGateway
from tests.unit import test_skill_relations as rel
from tests.unit import test_skill_scores as sco


class Log:
    def __init__(self):
        self.events = []

    async def record(self, operation, event, count=1):
        if count > 0:
            self.events.append((operation, event, count))


def test_scores_count_suggested_rejected_and_unknown_codes():
    log, ai = Log(), sco.Ai({"scores": [{"code": "EF02LP01", "stars": 3, "justification": "j"},
                                        {"code": "EI03EO01", "stars": 4, "justification": ""},
                                        {"code": "XX", "stars": 2, "justification": "j"}]})
    uc = GenerateSkillScoresUseCase(sco.Repo(), sco.Students("2° ANO"), ai, sco.Prompts(), sco.Settings(), log)
    assert asyncio.run(uc.execute("s1", {"user_id": "u"})).is_ok
    assert sorted(log.events) == sorted([("skill_scores", "unknown_code_discarded", 1),
                                         ("skill_scores", "rating_suggested", 1),
                                         ("skill_scores", "rating_rejected", 1)])


def test_regeneration_counts_created_overwritten_and_preserved():
    log, repo = Log(), rel.Repo()
    repo.doc["related"] = [{"id": "r1", "kind": "skill", "skill_id": "a", "direction": "both", "origin": "ai",
                            "reason": "", "x": None, "y": None}]
    ai = rel.Ai({"adaptation": "da IA", "justification": "j", "actions": ["a1"]})
    uc = GenerateRelationAdaptationsUseCase(repo, rel.Students(), ai, rel.Prompts(), rel.Settings(), log)
    for _ in range(2):
        assert asyncio.run(uc.execute("s1", "k1", rel.USER)).is_ok
    repo.plan[0]["actions"][0]["action"] = "ajustada pela professora"
    assert asyncio.run(uc.execute("s1", "k1", rel.USER)).is_ok
    assert [e[1] for e in log.events] == ["adaptation_created", "adaptation_overwritten", "edited_adaptation_preserved"]


class Gemini:
    def __init__(self, text):
        self.text = text

    def generate_text_tracked(self, **kw):
        usage = type("U", (), dict(model="m", input_tokens=1, output_tokens=1, total_tokens=2, duration_ms=1,
                                   cached_tokens=0))()
        return self.text, usage


class Usage:
    async def log(self, **kw):
        pass


def test_gateway_counts_accepted_and_rejected_json():
    log = Log()
    ok = AiGateway(Gemini('{"a": 1}'), Usage(), None, None, None, log)
    assert asyncio.run(ok.generate_json("op", "s", "p", None)) == {"a": 1}
    with pytest.raises(ValueError):
        asyncio.run(AiGateway(Gemini("sem json"), Usage(), None, None, None, log).generate_json("op", "s", "p", None))
    assert log.events == [("op", "json_accepted", 1), ("op", "json_rejected", 1)]
