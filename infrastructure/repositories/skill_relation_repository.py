"""Grafo de relações do aluno: um documento JSON por habilidade finalística (tabela student_skill_graphs)."""
import json
import uuid
from typing import Callable, Optional
from sqlalchemy import and_, func, or_, select

from core.interfaces.i_skill_relation_repository import ISkillRelationRepository, SkillRelationError  # noqa: F401
from infrastructure.database_context.database import Database
from infrastructure.models.bncc import BnccSkill, StudentSkillScore, StudentSkillEvent
from infrastructure.models.skill_relation import StudentSkillGraph
from core.services.skill_actions import normalize_adaptations, dump_adaptations, with_ids
from infrastructure.repositories.responsibles import default_responsible, fill_responsibles


def _empty() -> dict:
    return {"schema": 1, "related": []}


def _load(raw: Optional[str]) -> dict:
    try:
        doc = json.loads(raw) if raw else _empty()
    except Exception:
        doc = _empty()
    if not isinstance(doc, dict) or not isinstance(doc.get("related"), list):
        doc = _empty()
    return doc


def _brief(s: BnccSkill, score: int, observation: str = "") -> dict:
    return {"id": s.id, "code": s.code, "grade": s.grade, "area": s.area, "description": s.description,
            "score": score, "observation": observation}


class SkillRelationRepository(ISkillRelationRepository):
    def __init__(self, database: Database) -> None:
        self.database = database

    @staticmethod
    def _listed(student_id: str):
        """Condições base da lista: notas confirmadas de 1 a 4 estrelas, habilidades não removidas."""
        return (StudentSkillScore.student_id == student_id, BnccSkill.deleted == False,  # noqa: E712
                StudentSkillScore.score >= 1, StudentSkillScore.score <= 4,  # 0 e 5 estrelas não aparecem
                StudentSkillScore.score_confirmed == True)  # noqa: E712  só notas confirmadas pelo professor

    async def areas(self, student_id: str) -> list[str]:
        async with self.database.session() as session:
            rows = (await session.execute(
                select(BnccSkill.area).join(StudentSkillScore, BnccSkill.id == StudentSkillScore.skill_id)
                .where(*self._listed(student_id), BnccSkill.area.isnot(None), BnccSkill.area != "").distinct()
            )).scalars().all()
            return sorted(rows, key=str.casefold)

    async def overview(self, student_id: str, filters: Optional[dict] = None) -> list[dict]:
        f = filters or {}
        conds = list(self._listed(student_id))
        if f.get("q"):
            like = f"%{f['q'].strip()}%"
            conds.append(or_(BnccSkill.code.ilike(like), BnccSkill.description.ilike(like)))
        if f.get("stars") is not None:
            conds.append(StudentSkillScore.score == f["stars"])
        if f.get("purpose") == "base":
            conds.append(StudentSkillScore.is_base == True)  # noqa: E712
        elif f.get("purpose") == "finalistic":
            conds.append(StudentSkillScore.finalistic == True)  # noqa: E712
        if f.get("area"):
            conds.append(BnccSkill.area == f["area"])
        if f.get("date_from"):
            conds.append(func.date(StudentSkillScore.updated_at) >= f["date_from"])
        if f.get("date_to"):
            conds.append(func.date(StudentSkillScore.updated_at) <= f["date_to"])
        async with self.database.session() as session:
            rows = (await session.execute(
                select(StudentSkillScore, BnccSkill).join(BnccSkill, BnccSkill.id == StudentSkillScore.skill_id)
                .where(*conds)
                .order_by(BnccSkill.grade_order, BnccSkill.code)
            )).all()
            graphs = (await session.execute(select(StudentSkillGraph).where(StudentSkillGraph.student_id == student_id))).scalars().all()
            docs = {g.skill_id: _load(g.document)["related"] for g in graphs}
            linked_ids = {r["skill_id"] for rel in docs.values() for r in rel if r.get("skill_id")}  # já ligadas a alguma finalística
            scores = {sk.id: sc.score or 0 for sc, sk in rows}
            codes = {s.id: s for s in (await session.execute(
                select(BnccSkill).where(BnccSkill.id.in_(linked_ids)))).scalars().all()} if linked_ids else {}
            if linked_ids - set(scores):
                for sc in (await session.execute(select(StudentSkillScore).where(
                        StudentSkillScore.student_id == student_id, StudentSkillScore.skill_id.in_(linked_ids)))).scalars().all():
                    scores.setdefault(sc.skill_id, (sc.score or 0) if sc.score_confirmed else 0)

            def items(skill_id: str) -> list[dict]:  # os nós ligados à finalística (para listar no card)
                out = []
                for r in docs.get(skill_id, []):
                    if r.get("kind") == "field":
                        out.append({"id": None, "kind": "field", "label": r.get("field_key") or "", "score": None})
                    elif r.get("skill_id") in codes:
                        out.append({"id": r["skill_id"], "kind": "skill", "label": codes[r["skill_id"]].code,
                                    "score": scores.get(r["skill_id"], 0)})
                return out

            return [{**{k: v for k, v in _brief(sk, sc.score or 0).items() if k != "observation"},
                     "finalistic": bool(sc.finalistic), "is_base": bool(sc.is_base), "relations": len(docs.get(sk.id, [])), "items": items(sk.id),
                     "linked": sk.id in linked_ids,
                     "updated_at": sc.updated_at.isoformat() if sc.updated_at else None} for sc, sk in rows]

    async def load_view(self, student_id: str, skill_id: str) -> Optional[dict]:
        """Tudo o que a tela do grafo precisa numa só conexão (o banco é remoto: cada ida e volta custa ~100 ms).
        Devolve info, documento, revisão, nós relacionados e adaptações do plano; None se a habilidade não existe."""
        async with self.database.session() as session:
            rows = (await session.execute(
                select(BnccSkill, StudentSkillScore, StudentSkillGraph)
                .outerjoin(StudentSkillScore, and_(StudentSkillScore.skill_id == BnccSkill.id, StudentSkillScore.student_id == student_id))
                .outerjoin(StudentSkillGraph, and_(StudentSkillGraph.skill_id == BnccSkill.id, StudentSkillGraph.student_id == student_id))
                .where(BnccSkill.id == skill_id)
            )).first()
            if not rows or rows[0].deleted:
                return None
            skill, sc, graph = rows
            doc, revision = (_load(graph.document), graph.revision) if graph else (_empty(), 0)
            ids = [r["skill_id"] for r in doc["related"] if r.get("skill_id")]
            briefs: dict[str, dict] = {}
            if ids:
                for sk, rel_sc in (await session.execute(
                    select(BnccSkill, StudentSkillScore)
                    .outerjoin(StudentSkillScore, and_(StudentSkillScore.skill_id == BnccSkill.id, StudentSkillScore.student_id == student_id))
                    .where(BnccSkill.id.in_(ids), BnccSkill.deleted == False)  # noqa: E712
                )).all():
                    briefs[sk.id] = {**_brief(sk, (rel_sc.score or 0) if rel_sc else 0, (rel_sc.observation or "") if rel_sc else ""),
                                     "is_base": bool(rel_sc.is_base) if rel_sc else False,
                                     "score_justification": (rel_sc.score_justification or "") if rel_sc else "",
                                     "confirmed": bool(rel_sc.score_confirmed) if rel_sc else False}
            info = {**_brief(skill, sc.score if sc else 0, (sc.observation or "") if sc else ""),
                    "finalistic": bool(sc.finalistic) if sc else False, "is_base": bool(sc.is_base) if sc else False,
                    "confirmed": bool(sc.score_confirmed) if sc else False}
            plan = [{k: g.get(k) for k in ("id", "adaptation", "justification", "actions")}
                    for g in (normalize_adaptations(sc.actions) if sc else [])]
            return {"info": info, "doc": doc, "revision": revision, "briefs": briefs, "adaptations": plan}

    async def get_document(self, student_id: str, skill_id: str) -> tuple[dict, int]:
        async with self.database.session() as session:
            row = await session.get(StudentSkillGraph, (student_id, skill_id))
            return (_load(row.document), row.revision) if row else (_empty(), 0)

    async def mutate(self, student_id: str, skill_id: str, change: Callable[[dict], None], user: dict) -> tuple[dict, int]:
        async with self.database.session() as session:
            row = (await session.execute(
                select(StudentSkillGraph).where(StudentSkillGraph.student_id == student_id, StudentSkillGraph.skill_id == skill_id)
                .with_for_update())).scalars().first()
            doc = _load(row.document) if row else _empty()
            change(doc)  # pode abortar com SkillRelationError
            payload = json.dumps(doc, ensure_ascii=False)
            if row:
                row.document, row.revision, row.updated_by = payload, (row.revision or 0) + 1, user.get("username")
            else:
                row = StudentSkillGraph(student_id=student_id, skill_id=skill_id, document=payload, revision=1,
                                        updated_by=user.get("username"))
                session.add(row)
            await session.commit()
            return doc, row.revision

    async def find_skill_of_relation(self, student_id: str, relation_id: str) -> Optional[str]:
        async with self.database.session() as session:
            graphs = (await session.execute(select(StudentSkillGraph).where(StudentSkillGraph.student_id == student_id))).scalars().all()
            for g in graphs:
                if any(r.get("id") == relation_id for r in _load(g.document)["related"]):
                    return g.skill_id
            return None

    async def skill_info(self, student_id: str, skill_id: str) -> Optional[dict]:
        async with self.database.session() as session:
            skill = await session.get(BnccSkill, skill_id)
            if not skill or skill.deleted:
                return None
            sc = await session.get(StudentSkillScore, (student_id, skill_id))
            return {**_brief(skill, sc.score if sc else 0, (sc.observation or "") if sc else ""),
                    "finalistic": bool(sc.finalistic) if sc else False, "is_base": bool(sc.is_base) if sc else False,
                    "score_justification": (sc.score_justification or "") if sc else "", "confirmed": bool(sc.score_confirmed) if sc else False}

    async def skill_briefs(self, student_id: str, skill_ids: list[str]) -> dict[str, dict]:
        if not skill_ids:
            return {}
        async with self.database.session() as session:
            skills = {s.id: s for s in (await session.execute(
                select(BnccSkill).where(BnccSkill.id.in_(skill_ids), BnccSkill.deleted == False))).scalars().all()}  # noqa: E712
            scores = {sc.skill_id: sc for sc in (await session.execute(select(StudentSkillScore).where(
                StudentSkillScore.student_id == student_id, StudentSkillScore.skill_id.in_(skill_ids)))).scalars().all()}
            return {i: {**_brief(s, (scores[i].score or 0) if i in scores else 0, (scores[i].observation or "") if i in scores else ""),
                        "is_base": bool(scores[i].is_base) if i in scores else False,
                        "score_justification": (scores[i].score_justification or "") if i in scores else "",
                        "confirmed": bool(scores[i].score_confirmed) if i in scores else False}
                    for i, s in skills.items()}

    async def plan_adaptations(self, student_id: str, skill_id: str) -> list[dict]:
        async with self.database.session() as session:
            row = await session.get(StudentSkillScore, (student_id, skill_id))
            return [{k: g.get(k) for k in ("id", "adaptation", "justification", "actions")}
                    for g in (normalize_adaptations(row.actions) if row else [])]

    async def save_finalistic_adaptation(self, student_id: str, skill_id: str, group_id: Optional[str], adaptation: str,
                                         justification: str, actions: list[str]) -> str:
        async with self.database.session() as session:
            row = await session.get(StudentSkillScore, (student_id, skill_id))
            if not row:
                raise SkillRelationError("Habilidade do aluno não encontrada.")
            groups = with_ids(normalize_adaptations(row.actions))
            old = next((g for g in groups if group_id and g["id"] == group_id), None)
            old_actions = (old or {}).get("actions", [])
            new = {"id": (old or {}).get("id", ""), "adaptation": adaptation, "justification": justification,
                   # regerar mantém o id das ações já existentes (o card do Kanban é atualizado, não duplicado)
                   "actions": [{"id": old_actions[i]["id"] if i < len(old_actions) else "", "action": a} for i, a in enumerate(actions)]}
            if old:
                for k in ("responsible", "responsibles"):
                    if k in old:
                        new[k] = old[k]
                idx = next(i for i, g in enumerate(groups) if g["id"] == old["id"])
                groups[idx] = new
            else:
                default = await default_responsible(session, student_id)
                if default:
                    new["responsibles"] = [default]
                groups.append(new)
                idx = len(groups) - 1
            groups = with_ids(await fill_responsibles(session, groups))
            row.actions = dump_adaptations(groups)
            await session.commit()
            return groups[idx]["id"]

    async def replace_adaptations(self, student_id: str, skill_id: str, groups: list[dict]) -> list[dict]:
        async with self.database.session() as session:
            row = await session.get(StudentSkillScore, (student_id, skill_id))
            if not row:
                raise SkillRelationError("Habilidade do aluno não encontrada.")
            old = {g["id"]: g for g in with_ids(normalize_adaptations(row.actions))}
            default = await default_responsible(session, student_id)
            result = []
            for g in groups:
                prev = old.get(g.get("id") or "")
                new = {"id": prev["id"] if prev else "", "adaptation": g["adaptation"], "justification": g["justification"],
                       "actions": [{"id": a.get("id") or "", "action": a["action"]} for a in g["actions"]]}
                if prev:
                    for k in ("responsible", "responsibles"):
                        if k in prev:
                            new[k] = prev[k]
                elif default:
                    new["responsibles"] = [default]
                result.append(new)
            result = with_ids(await fill_responsibles(session, result)) if result else []
            row.actions = dump_adaptations(result)
            await session.commit()
            return [{k: g.get(k) for k in ("id", "adaptation", "justification", "actions")} for g in result]

    async def clear_adaptations(self, student_id: str, skill_id: str, user: dict) -> int:
        async with self.database.session() as session:
            row = await session.get(StudentSkillScore, (student_id, skill_id))
            total = len(normalize_adaptations(row.actions)) if row else 0
            if not row or not (total or row.adaptation or row.justification):
                return 0
            row.actions = row.adaptation = row.justification = None
            session.add(StudentSkillEvent(
                id=str(uuid.uuid4()), student_id=student_id, skill_id=skill_id, kind="plan",
                old_score=row.score, new_score=row.score, note="Adaptações apagadas porque uma relação foi removida.",
                user_id=user.get("user_id"), username=user.get("username"),
            ))
            await session.commit()
            return total

    async def candidates(self, student_id: str, exclude_skill_id: str) -> list[dict]:
        async with self.database.session() as session:
            rows = (await session.execute(
                select(StudentSkillScore, BnccSkill).join(BnccSkill, BnccSkill.id == StudentSkillScore.skill_id)
                .where(StudentSkillScore.student_id == student_id, BnccSkill.deleted == False,  # noqa: E712
                       BnccSkill.id != exclude_skill_id)
                .order_by(BnccSkill.grade_order, BnccSkill.code)
            )).all()
            return [{**_brief(sk, sc.score or 0, sc.observation or ""), "score_justification": sc.score_justification or ""}
                    for sc, sk in rows
                    if sc.score_confirmed and ((sc.score or 0) > 0 or (sc.observation or "").strip())]  # confirmadas, com estrela ou observação
