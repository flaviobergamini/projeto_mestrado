import json
import uuid
from datetime import datetime
from typing import Optional
from sqlalchemy import select
from core.interfaces.i_skill_plan_repository import ISkillPlanRepository
from core.services.skill_actions import adaptations_as_text, normalize_adaptations, dump_adaptations, actor_from_user, own_responsible, with_responsibles
from infrastructure.repositories.responsibles import default_responsible, fill_responsibles
from infrastructure.database_context.database import Database
from infrastructure.models.bncc import (
    BnccSkill, StudentSkillScore, StudentSkillEvent,
)
from infrastructure.models.pei_kanban_card import PeiKanbanCard
from infrastructure.models.pei_kanban_entry import PeiKanbanEntry


def _codes(raw: Optional[str]) -> list[str]:
    try:
        v = json.loads(raw) if raw else []
        return [str(x) for x in v] if isinstance(v, list) else []
    except Exception:
        return []


class SkillPlanRepository(ISkillPlanRepository):
    """Plano por habilidade: alvos das rodadas da IA, gravação dos rascunhos e sugestões de nota."""

    def __init__(self, database: Database) -> None:
        self.database = database

    async def plan_skills(self, student_id: str) -> list[dict]:
        """Habilidades do aluno que a IA PODE trabalhar: com "Trabalhar com a IA" marcado e com 1 a 4 estrelas
        (0 = ainda não iniciada; 5 = concluída, não se trabalha mais)."""
        async with self.database.session() as session:
            rows = await session.execute(
                select(StudentSkillScore, BnccSkill)
                .join(BnccSkill, BnccSkill.id == StudentSkillScore.skill_id)
                .where(
                    StudentSkillScore.student_id == student_id,
                    StudentSkillScore.ai_excluded == False, BnccSkill.deleted == False,  # noqa: E712
                    StudentSkillScore.score >= 1, StudentSkillScore.score <= 4,
                    StudentSkillScore.score_confirmed == True,  # noqa: E712
                )
                .order_by(BnccSkill.grade_order, BnccSkill.code)
            )
            return [{
                "skill_id": sk.id, "code": sk.code, "grade": sk.grade, "area": sk.area,
                "description": sk.description, "score": sc.score,
                "adaptation": sc.adaptation or "", "justification": sc.justification or "",
                "existing": adaptations_as_text(sc.actions), "experience_fields": _codes(sc.correlated_codes),
            } for sc, sk in rows.all()]

    async def apply_round1(self, student_id: str, drafts: dict[str, dict], user: dict) -> list[str]:
        """Grava rascunhos da IA SOMENTE em campos vazios (nunca sobrescreve texto humano).

        `drafts` é indexado por skill_id. Retorna os skill_ids realmente alterados."""
        changed: list[str] = []
        async with self.database.session() as session:
            for skill_id, d in drafts.items():
                row = await session.get(StudentSkillScore, (student_id, skill_id))
                if not row or row.ai_excluded or not 1 <= (row.score or 0) <= 4:
                    continue
                touched = False
                # gerar de novo ACRESCENTA adaptações; as que já existem (da professora ou de uma geração anterior) ficam
                new = normalize_adaptations(d.get("adaptations"))
                if new:
                    # quem clicou em gerar é o responsável pelas adaptações novas (professor logado); se for a coordenação,
                    # o responsável 1 do aluno
                    owner = own_responsible(actor_from_user(user)) or await default_responsible(session, student_id)
                    new = await fill_responsibles(session, [with_responsibles(g, [owner] if owner else []) for g in new])
                    row.actions = dump_adaptations(normalize_adaptations(row.actions) + new)
                    touched = True
                if not _codes(row.correlated_codes) and d.get("experience_fields"):
                    row.correlated_codes = json.dumps(d["experience_fields"], ensure_ascii=False)
                    touched = True
                if touched:
                    # a IA já trabalhou esta habilidade: desmarca "Trabalhar com a IA" (a professora marca de novo se quiser gerar mais)
                    row.ai_excluded = True
                    row.plan_ai_at = datetime.utcnow()
                    session.add(StudentSkillEvent(
                        id=str(uuid.uuid4()), student_id=student_id, skill_id=skill_id, kind="ai_plan",
                        old_score=row.score, new_score=row.score,
                        note="Rascunho do quadro gerado pela IA (revisar).",
                        user_id=user.get("user_id"), username=user.get("username"),
                    ))
                    changed.append(skill_id)
            await session.commit()
        return changed

    async def cards_by_skill(self, student_id: str, skill_ids: list[str]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {s: [] for s in skill_ids}
        if not skill_ids:
            return out
        async with self.database.session() as session:
            rows = await session.execute(
                select(PeiKanbanCard).where(
                    PeiKanbanCard.student_id == student_id, PeiKanbanCard.skill_id.in_(skill_ids),
                    PeiKanbanCard.deleted == False,  # noqa: E712
                ).order_by(PeiKanbanCard.created_at)
            )
            cards = rows.scalars().all()
            entries: dict[str, list[str]] = {}
            if cards:
                erows = await session.execute(
                    select(PeiKanbanEntry).where(PeiKanbanEntry.card_id.in_([c.id for c in cards]))
                    .order_by(PeiKanbanEntry.entry_date)
                )
                for e in erows.scalars().all():
                    if (e.text or "").strip() or e.reaction:
                        react = f" (reação do aluno {e.reaction}/5)" if e.reaction else ""
                        entries.setdefault(e.card_id, []).append(f"{e.entry_date:%d/%m/%Y}{react}: {(e.text or '').strip()}")
            for c in cards:
                out[c.skill_id].append({
                    "id": c.id, "title": c.title, "status": c.status,
                    "daily_log": " | ".join(entries.get(c.id, [])) or (c.daily_log or ""), "summary": c.summary or "",
                    "reaction": c.reaction, "score_at_creation": c.score_at_creation,
                    "updated_at": c.updated_at.isoformat() if c.updated_at else None,
                })
        return out

    async def skill_context(self, student_id: str, skill_id: str) -> Optional[dict]:
        async with self.database.session() as session:
            skill = await session.get(BnccSkill, skill_id)
            if not skill or skill.deleted:
                return None
            row = await session.get(StudentSkillScore, (student_id, skill_id))
            events = (await session.execute(
                select(StudentSkillEvent).where(
                    StudentSkillEvent.student_id == student_id, StudentSkillEvent.skill_id == skill_id,
                    StudentSkillEvent.kind.in_(("score", "ai_suggestion")),
                ).order_by(StudentSkillEvent.created_at)
            )).scalars().all()
        cards = (await self.cards_by_skill(student_id, [skill_id])).get(skill_id, [])
        confirmed = bool(row and row.score_confirmed)
        if not confirmed:  # sugestão da IA ainda não confirmada não entra no contexto
            events = [e for e in events if e.kind != "ai_suggestion"]
        return {
            "code": skill.code, "description": skill.description, "grade": skill.grade, "area": skill.area,
            "score": row.score if confirmed else 0, "ai_excluded": bool(row.ai_excluded) if row else True,
            "observation": (row.observation or "") if row else "", "adaptation": (row.adaptation or "") if row else "",
            "justification": (row.justification or "") if row else "", "actions": adaptations_as_text(row.actions) if row else "",
            "cards": cards,
            "score_history": [
                {"old": e.old_score, "new": e.new_score, "note": e.note or "",
                 "at": e.created_at.isoformat()[:10] if e.created_at else ""} for e in events
            ],
        }
