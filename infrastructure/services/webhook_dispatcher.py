"""Envio de eventos aos clientes externos (webhooks assinados). Nunca atrapalha a operação que gerou o evento:
roda em segundo plano, com timeout curto, e qualquer erro só vai para o log."""
import asyncio
import json
import logging
from datetime import datetime, timezone

import httpx

from core.constants.external_clients import SETTINGS_KEY, sign_body
from infrastructure.repositories.app_settings_repository import AppSettingsRepository

logger = logging.getLogger(__name__)
_TIMEOUT_S = 5
_background: set[asyncio.Task] = set()   # referência forte: evita a tarefa ser coletada antes de terminar


def build_payload(event: str, data: dict) -> bytes:
    # Só identificadores: nenhum dado pessoal sai no webhook. O cliente busca o resto pelo MCP.
    return json.dumps({"event": event, **data, "occurred_at": datetime.now(timezone.utc).isoformat()}, ensure_ascii=False).encode()


async def deliver(client: dict, event: str, body: bytes) -> int | None:
    """Envia a um cliente; devolve o status HTTP (None se não conseguiu conectar)."""
    headers = {"Content-Type": "application/json", "X-Event": event, "X-Signature": sign_body(client["webhook_secret"], body)}
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_S, follow_redirects=False) as http:
            resp = await http.post(client["webhook_url"], content=body, headers=headers)
        if resp.status_code >= 400:
            logger.warning("Webhook '%s' (%s) respondeu %s", client.get("name"), event, resp.status_code)
        return resp.status_code
    except Exception as exc:
        logger.warning("Webhook '%s' (%s) falhou: %s", client.get("name"), event, exc)
        return None


async def dispatch(database, event: str, data: dict) -> None:
    try:
        stored = await AppSettingsRepository(database).get(SETTINGS_KEY, {"clients": []})
        body = build_payload(event, data)
        targets = [c for c in stored.get("clients", []) if c.get("active") and c.get("webhook_url") and c.get("webhook_secret")
                   and event in (c.get("events") or [])]
        await asyncio.gather(*(deliver(c, event, body) for c in targets))
    except Exception:
        logger.exception("Falha ao despachar o evento %s", event)


def emit(database, event: str, data: dict) -> None:
    """Dispara em segundo plano (fire-and-forget). Sem loop de eventos ativo, não faz nada."""
    try:
        task = asyncio.get_running_loop().create_task(dispatch(database, event, data))
    except RuntimeError:
        return
    _background.add(task)
    task.add_done_callback(_background.discard)
