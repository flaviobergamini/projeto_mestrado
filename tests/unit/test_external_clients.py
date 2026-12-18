"""Clientes externos: chave própria (só o hash fica guardado), nível por módulo, webhooks assinados e auth do MCP."""
import asyncio
import json

import pytest
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from core.constants import external_clients as ec
from core.constants.mcp_access import MCP_DOMAINS, check_access
from infrastructure.services import webhook_dispatcher as wd
from mcp_server import auth as mcp_auth


def test_new_client_has_no_access_and_key_is_not_stored():
    client, key = ec.make_client("Agentes", {"diary": "read"}, "https://x.example/hook", None)
    assert key.startswith("spk_") and key not in json.dumps(client)
    assert client["levels"]["diary"] == "read" and client["levels"]["users"] == "none"
    assert set(client["levels"]) == set(MCP_DOMAINS) and client["events"] == list(ec.EVENTS)
    assert client["webhook_secret"].startswith("whsec_")
    public = ec.public_view(client)
    assert "key_hash" not in public and "webhook_secret" not in public and public["has_webhook_secret"]


def test_find_by_key_ignores_inactive_and_wrong_keys():
    c1, k1 = ec.make_client("A", None, None, None)
    c2, k2 = ec.make_client("B", None, None, None)
    c2["active"] = False
    assert ec.find_by_key([c1, c2], k1)["name"] == "A"
    assert ec.find_by_key([c1, c2], k2) is None and ec.find_by_key([c1, c2], "spk_nada") is None


def test_effective_level_is_the_stricter_of_global_and_client():
    eff = ec.stricter({d: "write" for d in MCP_DOMAINS}, {**{d: "none" for d in MCP_DOMAINS}, "diary": "read"})
    assert eff["diary"] == "read" and eff["users"] == "none"
    assert check_access(eff, "diary", "criar_entrada_diario")        # cliente só lê: escrita bloqueada
    assert check_access(eff, "diary", "listar_entradas_diario") is None
    both = ec.stricter({**{d: "write" for d in MCP_DOMAINS}, "diary": "none"}, {d: "write" for d in MCP_DOMAINS})
    assert both["diary"] == "none"                                   # o global também continua valendo


def test_webhook_url_must_be_https_except_localhost():
    assert ec.validate_webhook_url("https://a.example/h") is None
    assert ec.validate_webhook_url("http://localhost:8000/h") is None
    assert ec.validate_webhook_url("http://a.example/h") and ec.validate_webhook_url("ftp://a/h") and ec.validate_webhook_url("")


def test_signature_matches_what_the_agents_service_expects():
    import hashlib, hmac
    body = b'{"event":"student.created"}'
    assert ec.sign_body("s", body) == "sha256=" + hmac.new(b"s", body, hashlib.sha256).hexdigest()


def test_payload_has_only_ids():
    p = json.loads(wd.build_payload("student.created", {"student_id": "x"}))
    assert set(p) == {"event", "student_id", "occurred_at"}


def test_dispatch_sends_only_to_active_subscribed_clients(monkeypatch):
    a, _ = ec.make_client("ativo", None, "https://a.example/h", ["student.created"])
    b, _ = ec.make_client("outro-evento", None, "https://b.example/h", ["student.deleted"])
    c, _ = ec.make_client("inativo", None, "https://c.example/h", None)
    c["active"] = False
    d, _ = ec.make_client("sem-webhook", None, None, None)

    class FakeRepo:
        def __init__(self, db): pass
        async def get(self, key, default): return {"clients": [a, b, c, d]}

    sent = []
    async def fake_deliver(client, event, body): sent.append((client["name"], event)); return 200
    monkeypatch.setattr(wd, "AppSettingsRepository", FakeRepo)
    monkeypatch.setattr(wd, "deliver", fake_deliver)
    asyncio.run(wd.dispatch(None, "student.created", {"student_id": "1"}))
    assert sent == [("ativo", "student.created")]


def test_dispatch_never_raises(monkeypatch):
    class Boom:
        def __init__(self, db): pass
        async def get(self, *a): raise RuntimeError("banco fora")
    monkeypatch.setattr(wd, "AppSettingsRepository", Boom)
    asyncio.run(wd.dispatch(None, "student.created", {}))      # só loga


def test_emit_without_running_loop_is_a_noop():
    wd.emit(None, "student.created", {"student_id": "1"})      # sem loop ativo: não explode


# ── auth do MCP: a chave decide o nível, e o nível chega até a ferramenta ─────────────────────────────────
def _app(monkeypatch, client_levels):
    async def fake_resolve(token):
        return {"levels": client_levels} if token == "spk_cliente" else None
    monkeypatch.setattr(mcp_auth, "resolve_client", fake_resolve)

    async def who(request):
        return JSONResponse({"levels": mcp_auth.client_levels_var.get()})
    app = Starlette(routes=[Route("/x", who)])
    app.add_middleware(mcp_auth.ApiKeyMiddleware, api_key="global")
    return TestClient(app)


def test_global_key_has_no_client_restriction(monkeypatch):
    r = _app(monkeypatch, {"diary": "read"}).get("/x", headers={"Authorization": "Bearer global"})
    assert r.status_code == 200 and r.json()["levels"] is None


def test_client_key_exposes_its_levels_and_wrong_key_is_rejected(monkeypatch):
    c = _app(monkeypatch, {"diary": "read"})
    assert c.get("/x", headers={"Authorization": "Bearer spk_cliente"}).json()["levels"] == {"diary": "read"}
    assert c.get("/x", headers={"Authorization": "Bearer errada"}).status_code == 401
    assert c.get("/x").status_code == 401
