"""PEI: só administrador e coordenação geram, editam e excluem, mesmo sem perfil personalizado. Sem banco nem IA reais."""
import pytest
from fastapi.testclient import TestClient

from api import permission_levels
from api.student_access import guard_student_scope
from core.kernel.result import Result
from main import app

WRITERS = ["admin", "coordenacao"]
OTHERS = ["secretaria", "professor", "viewer", "parent", "therapist"]
AUTH = {"Authorization": "Bearer t"}


class FakeUseCase:
    def __init__(self, role):
        self.role = role

    async def execute(self, token):
        return Result.ok({"user_id": "u", "username": "u@x", "full_name": "U", "role": self.role, "is_active": True})


class FakeDatabase:
    """Nenhum perfil personalizado: vale só a regra de papel da rota."""
    def session(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, model, key):
        return None


class FakePeiRepo:
    def __init__(self):
        self.deleted = []

    async def get_by_id(self, pei_id):
        return None  # o guard_record deixa passar registro inexistente; aqui interessa só o papel

    async def list_by_student(self, student_id):
        return []

    async def update_text(self, pei_id, text):
        return {"id": pei_id, "pei_text": text}

    async def delete(self, pei_id):
        self.deleted.append(pei_id)
        return True


class FakeStudentRepo:
    async def get_by_id(self, student_id):
        return None  # a geração para em 404, antes de chamar a IA


@pytest.fixture
def client_for():
    permission_levels.invalidate()
    c = app.container
    providers = (c.database, c.validate_token_use_case, c.generated_pei_repository, c.student_repository)
    repo = FakePeiRepo()

    def make(role):
        for provider, fake in zip(providers, (FakeDatabase(), FakeUseCase(role), repo, FakeStudentRepo())):
            provider.override(fake)
        app.dependency_overrides[guard_student_scope] = lambda: None
        return TestClient(app), repo

    yield make
    for provider in providers:
        provider.reset_override()
    app.dependency_overrides.pop(guard_student_scope, None)
    permission_levels.invalidate()


@pytest.mark.parametrize("role", OTHERS)
def test_other_roles_cannot_generate_edit_or_delete(client_for, role):
    client, repo = client_for(role)
    assert client.post("/pei-gen/generate", json={"student_id": "s1"}, headers=AUTH).status_code == 403
    assert client.put("/pei-gen/saved/p1", json={"pei_text": "x"}, headers=AUTH).status_code == 403
    assert client.delete("/pei-gen/saved/p1", headers=AUTH).status_code == 403
    assert repo.deleted == []


@pytest.mark.parametrize("role", WRITERS)
def test_writers_pass_the_role_check(client_for, role):
    client, repo = client_for(role)
    assert client.post("/pei-gen/generate", json={"student_id": "s1"}, headers=AUTH).status_code == 404
    assert client.put("/pei-gen/saved/p1", json={"pei_text": "x"}, headers=AUTH).status_code == 200
    assert client.delete("/pei-gen/saved/p1", headers=AUTH).status_code == 204
    assert repo.deleted == ["p1"]


def test_reading_saved_peis_is_unchanged(client_for):
    client, _ = client_for("viewer")
    assert client.get("/pei-gen/saved?student_id=s1", headers=AUTH).status_code == 200
