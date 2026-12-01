"""Vínculo responsável ↔ aluno, visto pelo aluno. O escopo (quais alunos o usuário enxerga) vem da camada HTTP."""
from core.kernel.result import Result


class ParentLinksUseCases:
    def __init__(self, repository) -> None:
        self.repository = repository

    async def parents(self, scope=None) -> Result:
        return Result.ok(await self.repository.list_parent_accounts(scope))

    async def by_students(self, student_ids: list[str]) -> Result:
        return Result.ok(await self.repository.parent_ids_by_student(student_ids))

    async def set_for_student(self, student_id: str, parent_ids: list[str], scope=None) -> Result:
        allowed = {p["id"] for p in await self.repository.list_parent_accounts(scope)}
        if any(p not in allowed for p in parent_ids):
            return Result.bad_request("Há um responsável inválido ou fora das suas escolas.")
        await self.repository.set_parents_for_student(student_id, parent_ids)
        return Result.ok({"ok": True})
