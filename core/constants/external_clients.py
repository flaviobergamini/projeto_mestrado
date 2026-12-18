"""Clientes externos (ex.: serviço de agentes de IA): cada um tem a própria chave de API, o próprio nível de acesso por
módulo do MCP e, se quiser, um webhook para ser avisado de eventos (aluno criado/alterado/removido).

Ficam em `app_settings` (chave `external_clients`). Só o HASH da chave é guardado: a chave aparece uma única vez, ao criar.
O segredo do webhook precisa ficar legível (é com ele que assinamos), por isso é separado da chave de API.
"""
import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

from core.constants.mcp_access import DEFAULT_LEVEL, LEVELS, MCP_DOMAINS, NONE, READ, WRITE

SETTINGS_KEY = "external_clients"
EVENTS = ("student.created", "student.updated", "student.deleted")
KEY_PREFIX = "spk_"
_RANK = {NONE: 0, READ: 1, WRITE: 2}
# Padrão de um cliente novo: NADA liberado até o administrador escolher (diferente da chave global do MCP).
NEW_CLIENT_LEVEL = NONE


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_api_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def new_webhook_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def validate_webhook_url(url: str) -> str | None:
    """Mensagem de erro, ou None se a URL é aceitável. HTTPS obrigatório (http só para localhost, em testes)."""
    parsed = urlparse(url or "")
    if not parsed.hostname:
        return "URL do webhook inválida."
    if parsed.scheme == "https":
        return None
    if parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1"):
        return None
    return "O webhook precisa usar HTTPS (http só é aceito para localhost)."


def resolve_client_levels(stored: dict | None) -> dict[str, str]:
    stored = stored or {}
    return {d: (stored.get(d) if stored.get(d) in LEVELS else NEW_CLIENT_LEVEL) for d in MCP_DOMAINS}


def stricter(a: dict[str, str], b: dict[str, str]) -> dict[str, str]:
    """Nível efetivo por módulo = o mais restrito entre a configuração global e a do cliente."""
    return {d: min((a.get(d, DEFAULT_LEVEL), b.get(d, DEFAULT_LEVEL)), key=_RANK.__getitem__) for d in MCP_DOMAINS}


def make_client(name: str, levels: dict | None, webhook_url: str | None, events: list[str] | None) -> tuple[dict, str]:
    """(registro, chave em texto puro). A chave nunca é guardada."""
    key = new_api_key()
    return {
        "id": uuid.uuid4().hex[:12], "name": name.strip(), "active": True,
        "key_hash": hash_key(key), "key_hint": key[:8] + "…" + key[-4:],
        "levels": resolve_client_levels(levels),
        "webhook_url": webhook_url or None, "webhook_secret": new_webhook_secret() if webhook_url else None,
        "events": [e for e in (events or EVENTS) if e in EVENTS],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }, key


def public_view(client: dict) -> dict:
    """O que a API devolve: nunca o hash da chave nem o segredo do webhook."""
    return {k: client.get(k) for k in ("id", "name", "active", "key_hint", "levels", "webhook_url", "events", "created_at")} | {
        "has_webhook_secret": bool(client.get("webhook_secret"))}


def find_by_key(clients: list[dict], key: str) -> dict | None:
    digest = hash_key(key)
    for c in clients:
        if c.get("active") and hmac.compare_digest(c.get("key_hash", ""), digest):
            return c
    return None


def sign_body(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
