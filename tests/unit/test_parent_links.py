"""Vínculo de responsáveis pelo aluno: só responsáveis que o usuário enxerga podem ser vinculados."""
import asyncio

from core.kernel.container import Container  # noqa: F401  (evita import circular)
from core.use_case.links.parent_links_use_cases import ParentLinksUseCases


class Repo:
    saved = None

    async def list_parent_accounts(self, scope=None):
        return [{"id": "p1"}] if scope is not None else [{"id": "p1"}, {"id": "p2"}]

    async def set_parents_for_student(self, student_id, parent_ids):
        self.saved = (student_id, parent_ids)


def test_cannot_link_a_parent_outside_the_scope():
    repo = Repo()
    uc = ParentLinksUseCases(repo)
    assert asyncio.run(uc.set_for_student("s1", ["p1", "p2"], scope="escola")).is_bad_request and repo.saved is None
    assert asyncio.run(uc.set_for_student("s1", ["p1"], scope="escola")).is_ok and repo.saved == ("s1", ["p1"])
    assert asyncio.run(uc.set_for_student("s1", ["p2"])).is_ok          # admin
    assert asyncio.run(uc.set_for_student("s1", [], scope="escola")).is_ok and repo.saved == ("s1", [])
