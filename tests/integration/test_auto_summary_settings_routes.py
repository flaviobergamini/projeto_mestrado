"""Configuração do resumo automático: só o administrador lê e altera. Sem banco real."""
import pytest
from fastapi.testclient import TestClient

from api.dependencies import get_current_user
from api.student_access import guard_student_scope
from core.config import settings
from core.use_case.diary_summary.auto_summary_use_cases import AutoSummarySettingsUseCase
from main import app

URL = "/diary-summary/auto-settings"
BODY = {"enabled": True, "source": "family", "weekday": 5, "time": "18:30"}


class FakeSettings:
    def __init__(self):
        self.data = {}

    async def get(self, key, default):
        return {**default, **self.data.get(key, {})}

    async def set(self, key, value):
        self.data[key] = value
        return value


@pytest.fixture
def client_for():
    store = FakeSettings()

    def make(role):
        app.container.auto_summary_settings_use_case.override(AutoSummarySettingsUseCase(store))
        app.dependency_overrides[guard_student_scope] = lambda: None
        app.dependency_overrides[get_current_user] = lambda: {"user_id": "u", "role": role}
        return TestClient(app), store

    yield make
    app.container.auto_summary_settings_use_case.reset_override()
    app.dependency_overrides.clear()


def test_admin_reads_and_changes(client_for):
    client, _ = client_for("admin")
    assert client.get(URL).json()["enabled"] is False
    saved = client.put(URL, json=BODY)
    assert saved.status_code == 200
    assert {k: saved.json()[k] for k in BODY} == BODY
    assert saved.json()["next_run"]
    assert client.get(URL).json()["enabled"] is True


def test_invalid_time_is_refused(client_for):
    client, store = client_for("admin")
    assert client.put(URL, json={**BODY, "time": "99:00"}).status_code == 400
    assert store.data == {}


@pytest.mark.parametrize("role", ["coordenacao", "secretaria", "professor", "viewer", "parent", "therapist"])
def test_other_roles_are_refused(client_for, role):
    client, store = client_for(role)
    assert client.get(URL).status_code == 403
    assert client.put(URL, json=BODY).status_code == 403
    assert store.data == {}


def test_scheduler_is_off_outside_the_server():
    assert settings.SCHEDULER_ENABLED is False
