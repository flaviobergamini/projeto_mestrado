import uuid
from typing import Optional
from sqlalchemy import select, or_, delete as sa_delete

from infrastructure.database_context.database import Database
from infrastructure.models.parent_student_link import ParentStudentLink
from infrastructure.models.student import Student
from infrastructure.models.user_profile import UserProfile


class ParentStudentLinkRepository:
    def __init__(self, database: Database):
        self._db = database

    async def link(self, parent_user_id: str, student_id: str) -> dict:
        async with self._db.session() as session:
            existing = await session.execute(
                select(ParentStudentLink).where(
                    ParentStudentLink.parent_user_id == parent_user_id,
                    ParentStudentLink.student_id == student_id,
                )
            )
            row = existing.scalar_one_or_none()
            if row:
                row.deleted = False
            else:
                row = ParentStudentLink(
                    id=str(uuid.uuid4()),
                    parent_user_id=parent_user_id,
                    student_id=student_id,
                )
                session.add(row)
            await session.commit()
            return {"parent_user_id": parent_user_id, "student_id": student_id}

    async def unlink(self, parent_user_id: str, student_id: str) -> None:
        async with self._db.session() as session:
            await session.execute(
                sa_delete(ParentStudentLink).where(
                    ParentStudentLink.parent_user_id == parent_user_id,
                    ParentStudentLink.student_id == student_id,
                )
            )
            await session.commit()

    async def get_students_for_parent(self, parent_user_id: str) -> list[dict]:
        async with self._db.session() as session:
            result = await session.execute(
                select(Student)
                .join(ParentStudentLink, ParentStudentLink.student_id == Student.id)
                .where(
                    ParentStudentLink.parent_user_id == parent_user_id,
                    ParentStudentLink.deleted == False,
                    Student.deleted == False,
                )
            )
            return [{"id": s.id, "name": s.name, "grade": s.grade, "class_name": s.class_name} for s in result.scalars()]

    async def get_parents_for_student(self, student_id: str) -> list[dict]:
        async with self._db.session() as session:
            result = await session.execute(
                select(UserProfile)
                .join(ParentStudentLink, ParentStudentLink.parent_user_id == UserProfile.id)
                .where(
                    ParentStudentLink.student_id == student_id,
                    ParentStudentLink.deleted == False,
                    UserProfile.deleted == False,
                )
            )
            return [{"id": u.id, "full_name": u.full_name, "username": u.username} for u in result.scalars()]

    async def is_linked(self, parent_user_id: str, student_id: str) -> bool:
        async with self._db.session() as session:
            result = await session.execute(
                select(ParentStudentLink).where(
                    ParentStudentLink.parent_user_id == parent_user_id,
                    ParentStudentLink.student_id == student_id,
                    ParentStudentLink.deleted == False,
                )
            )
            return result.scalar_one_or_none() is not None

    async def set_students_for_parent(self, parent_user_id: str, student_ids: list[str]) -> None:
        async with self._db.session() as session:
            await session.execute(
                sa_delete(ParentStudentLink).where(
                    ParentStudentLink.parent_user_id == parent_user_id,
                )
            )
            for sid in student_ids:
                session.add(ParentStudentLink(
                    id=str(uuid.uuid4()),
                    parent_user_id=parent_user_id,
                    student_id=sid,
                ))
            await session.commit()

    # ----- vínculo visto pelo aluno (tela Vínculos > Responsáveis) -----
    async def list_parent_accounts(self, scope=None) -> list[dict]:
        """Contas de responsável. Com `scope` (condição sobre Student), só as sem nenhum vínculo ou ligadas a um aluno
        do escopo: a coordenação não enxerga responsáveis de alunos de outras escolas."""
        async with self._db.session() as session:
            query = select(UserProfile).where(UserProfile.role == "parent", UserProfile.deleted == False)  # noqa: E712
            if scope is not None:
                linked = select(ParentStudentLink.parent_user_id).where(ParentStudentLink.deleted == False)  # noqa: E712
                in_scope = linked.where(ParentStudentLink.student_id.in_(select(Student.id).where(scope)))
                query = query.where(or_(UserProfile.id.not_in(linked), UserProfile.id.in_(in_scope)))
            rows = (await session.execute(query)).scalars().all()
            return sorted(({"id": u.id, "full_name": u.full_name, "username": u.username, "is_active": u.is_active} for u in rows),
                          key=lambda p: (p["full_name"] or p["username"]).lower())

    async def parent_ids_by_student(self, student_ids: list[str]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {i: [] for i in student_ids}
        if not student_ids:
            return out
        async with self._db.session() as session:
            rows = await session.execute(
                select(ParentStudentLink.student_id, ParentStudentLink.parent_user_id)
                .join(UserProfile, UserProfile.id == ParentStudentLink.parent_user_id)
                .where(ParentStudentLink.student_id.in_(student_ids), ParentStudentLink.deleted == False,  # noqa: E712
                       UserProfile.deleted == False, UserProfile.role == "parent"))  # noqa: E712
            for student_id, parent_id in rows.all():
                out[student_id].append(parent_id)
        return out

    async def set_parents_for_student(self, student_id: str, parent_user_ids: list[str]) -> None:
        async with self._db.session() as session:
            await session.execute(sa_delete(ParentStudentLink).where(ParentStudentLink.student_id == student_id))
            for parent_id in dict.fromkeys(parent_user_ids):
                session.add(ParentStudentLink(id=str(uuid.uuid4()), parent_user_id=parent_id, student_id=student_id))
            await session.commit()
