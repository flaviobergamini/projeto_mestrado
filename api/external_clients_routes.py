"""Clientes externos da plataforma (somente administrador): chave de API própria, nível de acesso por módulo do MCP e webhook.
A chave é mostrada UMA vez (ao criar ou rotacionar); depois só o hash existe."""
import asyncio

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from api.dependencies import require_roles
from core.constants.external_clients import (
    EVENTS, SETTINGS_KEY, find_by_key, make_client, new_api_key, hash_key, new_webhook_secret, public_view,
    resolve_client_levels, validate_webhook_url,
)
from core.constants.mcp_access import LEVELS, MCP_DOMAINS
from core.kernel.container import Container
from infrastructure.repositories.app_settings_repository import AppSettingsRepository
from infrastructure.services.webhook_dispatcher import build_payload, deliver

router = APIRouter(prefix="/external-clients", tags=["External Clients"])
admin = require_roles("admin")


class ClientCreate(BaseModel):
    name: str
    levels: dict[str, str] | None = None        # {módulo: none|read|write}; ausente = sem acesso
    webhook_url: str | None = None
    events: list[str] | None = None


class ClientPatch(BaseModel):
    name: str | None = None
    active: bool | None = None
    levels: dict[str, str] | None = None
    webhook_url: str | None = None              # "" remove o webhook
    events: list[str] | None = None


def _check_levels(levels: dict[str, str] | None) -> None:
    if levels and (any(d not in MCP_DOMAINS for d in levels) or any(v not in LEVELS for v in levels.values())):
        raise HTTPException(400, f"Módulos válidos: {sorted(MCP_DOMAINS)}; níveis: {list(LEVELS)}.")


def _check_events(events: list[str] | None) -> None:
    if events and any(e not in EVENTS for e in events):
        raise HTTPException(400, f"Eventos válidos: {list(EVENTS)}.")


def _check_url(url: str | None) -> None:
    if url:
        err = validate_webhook_url(url)
        if err:
            raise HTTPException(400, err)


async def _load(repo: AppSettingsRepository) -> list[dict]:
    return (await repo.get(SETTINGS_KEY, {"clients": []}))["clients"]


async def _save(repo: AppSettingsRepository, clients: list[dict]) -> None:
    await repo.set(SETTINGS_KEY, {"clients": clients})


def _get(clients: list[dict], client_id: str) -> dict:
    found = next((c for c in clients if c["id"] == client_id), None)
    if not found:
        raise HTTPException(404, "Cliente não encontrado.")
    return found


@router.get("")
@inject
async def list_clients(current_user: dict = Depends(admin), repo: AppSettingsRepository = Depends(Provide[Container.app_settings_repository])):
    return {"events": list(EVENTS), "domains": list(MCP_DOMAINS), "clients": [public_view(c) for c in await _load(repo)]}


@router.post("", status_code=status.HTTP_201_CREATED)
@inject
async def create_client(body: ClientCreate, current_user: dict = Depends(admin),
                        repo: AppSettingsRepository = Depends(Provide[Container.app_settings_repository])):
    if not body.name.strip():
        raise HTTPException(400, "Informe o nome do cliente.")
    _check_levels(body.levels); _check_events(body.events); _check_url(body.webhook_url)
    client, key = make_client(body.name, body.levels, body.webhook_url, body.events)
    await _save(repo, [*await _load(repo), client])
    # única vez em que a chave (e o segredo do webhook) aparecem
    return {**public_view(client), "api_key": key, "webhook_secret": client["webhook_secret"]}


@router.patch("/{client_id}")
@inject
async def update_client(client_id: str, body: ClientPatch, current_user: dict = Depends(admin),
                        repo: AppSettingsRepository = Depends(Provide[Container.app_settings_repository])):
    clients = await _load(repo)
    client = _get(clients, client_id)
    _check_levels(body.levels); _check_events(body.events); _check_url(body.webhook_url)
    secret_once = None
    if body.name is not None:
        client["name"] = body.name.strip() or client["name"]
    if body.active is not None:
        client["active"] = body.active
    if body.levels is not None:
        client["levels"] = resolve_client_levels({**client["levels"], **body.levels})
    if body.events is not None:
        client["events"] = [e for e in body.events if e in EVENTS]
    if body.webhook_url is not None:
        client["webhook_url"] = body.webhook_url or None
        if not body.webhook_url:
            client["webhook_secret"] = None
        elif not client.get("webhook_secret"):
            secret_once = client["webhook_secret"] = new_webhook_secret()
    await _save(repo, clients)
    return {**public_view(client), **({"webhook_secret": secret_once} if secret_once else {})}


@router.post("/{client_id}/rotate-key")
@inject
async def rotate_key(client_id: str, current_user: dict = Depends(admin),
                     repo: AppSettingsRepository = Depends(Provide[Container.app_settings_repository])):
    """Gera nova chave; a antiga deixa de valer na hora (o MCP confere a lista a cada poucos segundos)."""
    clients = await _load(repo)
    client = _get(clients, client_id)
    key = new_api_key()
    client["key_hash"], client["key_hint"] = hash_key(key), key[:8] + "…" + key[-4:]
    await _save(repo, clients)
    return {**public_view(client), "api_key": key}


@router.post("/{client_id}/test-webhook")
@inject
async def test_webhook(client_id: str, current_user: dict = Depends(admin),
                       repo: AppSettingsRepository = Depends(Provide[Container.app_settings_repository])):
    client = _get(await _load(repo), client_id)
    if not client.get("webhook_url"):
        raise HTTPException(400, "Este cliente não tem webhook.")
    code = await deliver(client, "ping", build_payload("ping", {}))
    return {"delivered": code is not None and code < 400, "status_code": code}


@router.delete("/{client_id}", status_code=status.HTTP_204_NO_CONTENT)
@inject
async def delete_client(client_id: str, current_user: dict = Depends(admin),
                        repo: AppSettingsRepository = Depends(Provide[Container.app_settings_repository])):
    clients = await _load(repo)
    _get(clients, client_id)
    await _save(repo, [c for c in clients if c["id"] != client_id])
