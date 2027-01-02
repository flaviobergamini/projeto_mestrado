"""Invariantes de agência do professor, fluxo a fluxo, com as consultas reais num SQLite em memória.

I1: nota sugerida pela IA e não confirmada não é consumida como fato.
I2: a IA não sobrescreve o que o professor marcou/confirmou; confirmar nota da IA exige justificativa.
(I3, preservação de edições na regeneração, está em test_skill_relations.py.)
"""
import asyncio
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.kernel.container import Container  # noqa: F401  (evita import circular)
from core.interfaces.i_bncc_repository import BnccError
from core.use_case.skill_relations.skill_relation_use_cases import build_view
from infrastructure.database_context.database import Base
from infrastructure.models.bncc import BnccSkill, SkillReport, StudentSkillEvent, StudentSkillScore
from infrastructure.models.pei_kanban_card import PeiKanbanCard
from infrastructure.models.skill_relation import StudentSkillGraph
from infrastructure.models.student import Student
from infrastructure.repositories.bncc_repository import BnccRepository
from infrastructure.repositories.pei_kanban_repository import PeiKanbanRepository
from infrastructure.repositories.skill_plan_repository import SkillPlanRepository
from infrastructure.repositories.skill_relation_repository import SkillRelationRepository
from infrastructure.services.bncc_context import BnccContext

SID = "s1"
USER = {"user_id": "u", "username": "prof"}


class _AsyncSession:
    """Interface assíncrona mínima sobre uma sessão síncrona do SQLAlchemy."""

    def __init__(self, s):
        self.s = s

    async def execute(self, *a, **k):
        return self.s.execute(*a, **k)

    async def get(self, *a, **k):
        return self.s.get(*a, **k)

    async def scalar(self, *a, **k):
        return self.s.scalar(*a, **k)

    async def scalars(self, *a, **k):
        return self.s.scalars(*a, **k)

    async def commit(self):
        self.s.commit()

    async def flush(self):
        self.s.flush()

    async def refresh(self, obj):
        self.s.refresh(obj)

    async def delete(self, obj):
        self.s.delete(obj)

    def add(self, obj):
        self.s.add(obj)


class Db:
    def __init__(self):
        self.engine = create_engine("sqlite://")
        tables = [m.__table__ for m in (Student, BnccSkill, StudentSkillScore, StudentSkillEvent,
                                        SkillReport, StudentSkillGraph, PeiKanbanCard)]
        Base.metadata.create_all(self.engine, tables=tables)

    @asynccontextmanager
    async def session(self):
        with Session(self.engine) as s:
            yield _AsyncSession(s)

    def add(self, *rows):
        with Session(self.engine) as s:
            s.add_all(rows)
            s.commit()

    def score(self, skill_id):
        with Session(self.engine) as s:
            row = s.get(StudentSkillScore, (SID, skill_id))
            return row.score, row.score_source, row.score_confirmed


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def db():
    """CONF: 3 estrelas confirmadas pelo professor. PEND: 3 estrelas sugeridas pela IA, sem confirmação."""
    d = Db()
    d.add(Student(id=SID, name="Aluno Teste"))
    for n, (sid, code) in enumerate((("conf", "EF01XX01"), ("pend", "EF01XX02"), ("base", "EF01XX03"))):
        d.add(BnccSkill(id=sid, stage="fundamental", grade="1º ano", area="Área", code=code, description=code, position=n))
    d.add(StudentSkillScore(student_id=SID, skill_id="conf", score=3, score_source="teacher", score_confirmed=True,
                            ai_excluded=False, finalistic=True),
          StudentSkillScore(student_id=SID, skill_id="pend", score=3, score_source="ai", score_confirmed=False,
                            score_justification="sugestão", ai_excluded=False, finalistic=True))
    return d


# ── I1: cada leitor de nota ──────────────────────────────────────────────────

def test_rating_screen_shows_the_pending_suggestion_as_pending(db):
    items = {i["code"]: i for i in run(BnccRepository(db).student_skills(SID))}
    assert items["EF01XX02"]["score"] == 3 and items["EF01XX02"]["score_confirmed"] is False


def test_i1_skill_report(db):
    report = run(BnccRepository(db).create_report(SID, {}, USER))
    skills = {s["code"]: s["score"] for g in report["content"]["groups"] for a in g["areas"] for s in a["skills"]}
    assert skills["EF01XX01"] == 3 and skills["EF01XX02"] == 0


def test_i1_report_block_for_chat(db):
    text = run(BnccContext(db, None, None).starred_report_block(SID))
    assert "EF01XX01" in text and "EF01XX02" not in text


def test_i1_curriculum_catalogue_in_prompts(db):
    text = run(BnccContext(db, None, None).student_catalog(SID))
    assert "EF01XX01" in text and "EF01XX02" not in text


def test_i1_plan_targets(db):
    assert [s["code"] for s in run(SkillPlanRepository(db).plan_skills(SID))] == ["EF01XX01"]


def test_i1_skill_context_for_summaries(db):
    repo = SkillPlanRepository(db)
    assert run(repo.skill_context(SID, "conf"))["score"] == 3
    assert run(repo.skill_context(SID, "pend"))["score"] == 0


def test_i1_relation_list(db):
    assert [i["code"] for i in run(SkillRelationRepository(db).overview(SID))] == ["EF01XX01"]


def test_i1_relation_candidates(db):
    codes = [c["code"] for c in run(SkillRelationRepository(db).candidates(SID, "base"))]
    assert codes == ["EF01XX01"]


def test_i1_relation_map_nodes(db):
    repo = SkillRelationRepository(db)
    nodes = [{"id": f"r{s}", "kind": "skill", "skill_id": s, "direction": "both", "origin": "manual", "reason": "",
              "x": None, "y": None} for s in ("conf", "pend")]
    run(repo.mutate(SID, "base", lambda doc: doc["related"].extend(nodes), USER))
    stars = {r["related_skill"]["code"]: r["related_skill"]["score"]
             for r in run(build_view(repo, SID, "base"))["relations"]}
    assert stars == {"EF01XX01": 3, "EF01XX02": 0}


def test_i1_task_board_computed_rating(db):
    for n, skill in enumerate(("conf", "pend")):
        db.add(PeiKanbanCard(id=f"c{n}", student_id=SID, skill_id=skill, title="t", status="done", deleted=False))
    repo = PeiKanbanRepository(db)
    assert run(repo.sync_skill_score(SID, "conf")) == 5
    assert run(repo.sync_skill_score(SID, "pend")) is None and db.score("pend")[0] == 3


# ── I2: escrita protegida ────────────────────────────────────────────────────

def test_i2_model_cannot_overwrite_teacher_or_earlier_rating(db):
    picks = [{"skill_id": s, "stars": 1, "justification": "j"} for s in ("conf", "pend", "base")]
    done = run(BnccRepository(db).apply_ai_scores(SID, picks, USER))
    assert done == {"base"}
    assert db.score("conf") == (3, "teacher", True) and db.score("pend") == (3, "ai", False)
    assert db.score("base") == (1, "ai", False)


def test_i2_confirming_a_model_rating_requires_its_justification(db):
    repo = BnccRepository(db)
    with pytest.raises(BnccError):
        run(repo.set_score(SID, "pend", {"score_justification": "", "confirm": True}, USER))
    assert db.score("pend")[2] is False


def test_i1_relation_map_central_node(db):
    repo = SkillRelationRepository(db)
    assert run(build_view(repo, SID, "conf"))["skill"]["score"] == 3
    assert run(build_view(repo, SID, "pend"))["skill"]["score"] == 0


def test_i1_relation_list_linked_items(db):
    repo = SkillRelationRepository(db)
    nodes = [{"id": "r1", "kind": "skill", "skill_id": "pend", "direction": "both", "origin": "manual", "reason": "",
              "x": None, "y": None}]
    run(repo.mutate(SID, "conf", lambda doc: doc["related"].extend(nodes), USER))
    items = run(repo.overview(SID))[0]["items"]
    assert [(i["label"], i["score"]) for i in items] == [("EF01XX02", 0)]
