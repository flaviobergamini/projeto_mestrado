"""Prompts de IA (todos os escopos). Ver, criar, editar, ativar e excluir: administrador e coordenação."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional
from dependency_injector.wiring import inject, Provide

from api.dependencies import require_roles
from core.constants.prompt_defaults import PROMPT_REGISTRY, ALL_SCOPES
from core.constants.ai_flows import PIPELINE, FLOWS
from core.kernel.container import Container
from core.constants.ai_sources import SCOPE_SOURCES, settings_key, resolve_sources
from infrastructure.repositories.app_settings_repository import AppSettingsRepository
from infrastructure.repositories.prompt_repository import PromptRepository

router = APIRouter(prefix="/prompts", tags=["Prompts"])

VALID_SCOPES = set(ALL_SCOPES)
prompt_managers = require_roles("admin", "coordenacao")


class PromptCreate(BaseModel):
    name: str
    description: Optional[str] = ""
    content: str


class SourcesBody(BaseModel):
    sources: list[str]


class PromptUpdate(BaseModel):
    name: str
    description: Optional[str] = ""
    content: str


def _check_scope(scope: str):
    if scope not in VALID_SCOPES:
        raise HTTPException(status_code=400, detail=f"Escopo inválido. Use: {sorted(VALID_SCOPES)}")


@router.get("")
@inject
async def list_scopes(
    current_user: dict = Depends(prompt_managers),
    repo: PromptRepository = Depends(Provide[Container.prompt_repository]),
):
    """Todos os escopos de prompt (rótulo, descrição, se exige JSON) e qual está em uso."""
    out = []
    for scope in ALL_SCOPES:
        meta = PROMPT_REGISTRY[scope]
        active = await repo.get_active(scope)
        out.append({
            "scope": scope, "label": meta["label"], "description": meta["description"],
            "json_output": meta["json_output"], "placeholders": meta["placeholders"],
            "active_name": active["name"], "using_default": bool(active.get("is_base")),
            "updated_at": active.get("updated_at"),
        })
    return out


@router.get("/ai-flows")
async def ai_flows(current_user: dict = Depends(prompt_managers)):
    """Fluxograma de anonimização: todas as chamadas à IA, com entradas, anonimização, prompt e saída."""
    labels = {k: v["label"] for k, v in PROMPT_REGISTRY.items()}
    return {"pipeline": PIPELINE, "flows": [{**f, "scope_label": labels.get(f["scope"]) if f["scope"] else None} for f in FLOWS]}


@router.get("/{scope}/sources")
@inject
async def get_scope_sources(
    scope: str,
    current_user: dict = Depends(prompt_managers),
    settings: AppSettingsRepository = Depends(Provide[Container.app_settings_repository]),
):
    """Fontes que o prompt do escopo pode receber. `editable` = false quando a fonte é escolhida a cada uso."""
    _check_scope(scope)
    cfg = SCOPE_SOURCES.get(scope)
    if not cfg:
        return {"editable": False, "sources": [], "source_options": []}
    stored = (await settings.get(settings_key(scope), {})).get("sources")
    return {"editable": True, "sources": resolve_sources(scope, stored), "source_options": cfg["options"]}


@router.put("/{scope}/sources")
@inject
async def save_scope_sources(
    scope: str,
    body: SourcesBody,
    current_user: dict = Depends(require_roles("admin")),
    settings: AppSettingsRepository = Depends(Provide[Container.app_settings_repository]),
):
    _check_scope(scope)
    cfg = SCOPE_SOURCES.get(scope)
    if not cfg:
        raise HTTPException(status_code=400, detail="As fontes deste prompt são escolhidas a cada uso, não aqui.")
    if not body.sources or any(s not in cfg["options"] for s in body.sources):
        raise HTTPException(status_code=400, detail="Escolha ao menos uma fonte válida.")
    await settings.set(settings_key(scope), {"sources": [s for s in cfg["options"] if s in body.sources]})
    return {"editable": True, "sources": resolve_sources(scope, body.sources), "source_options": cfg["options"]}


@router.get("/{scope}/active")
@inject
async def get_active_prompt(
    scope: str,
    current_user: dict = Depends(prompt_managers),
    repo: PromptRepository = Depends(Provide[Container.prompt_repository]),
):
    _check_scope(scope)
    return await repo.get_active(scope)


@router.get("/{scope}")
@inject
async def list_prompts(
    scope: str,
    current_user: dict = Depends(prompt_managers),
    repo: PromptRepository = Depends(Provide[Container.prompt_repository]),
):
    _check_scope(scope)
    return await repo.list_all(scope)


@router.post("/{scope}", status_code=201)
@inject
async def create_prompt(
    scope: str,
    body: PromptCreate,
    current_user: dict = Depends(prompt_managers),
    repo: PromptRepository = Depends(Provide[Container.prompt_repository]),
):
    _check_scope(scope)
    return await repo.create(scope, body.name, body.description or "", body.content)


@router.put("/{scope}/{prompt_id}")
@inject
async def update_prompt(
    scope: str,
    prompt_id: str,
    body: PromptUpdate,
    current_user: dict = Depends(prompt_managers),
    repo: PromptRepository = Depends(Provide[Container.prompt_repository]),
):
    _check_scope(scope)
    updated = await repo.update(prompt_id, body.name, body.description or "", body.content)
    if not updated:
        raise HTTPException(status_code=404, detail="Prompt não encontrado.")
    return updated


@router.post("/{scope}/{prompt_id}/activate")
@inject
async def activate_prompt(
    scope: str,
    prompt_id: str,
    current_user: dict = Depends(prompt_managers),
    repo: PromptRepository = Depends(Provide[Container.prompt_repository]),
):
    _check_scope(scope)
    result = await repo.activate(scope, prompt_id)
    if not result:
        raise HTTPException(status_code=404, detail="Prompt não encontrado.")
    return result


@router.delete("/{scope}/{prompt_id}", status_code=204)
@inject
async def delete_prompt(
    scope: str,
    prompt_id: str,
    current_user: dict = Depends(prompt_managers),
    repo: PromptRepository = Depends(Provide[Container.prompt_repository]),
):
    _check_scope(scope)
    deleted = await repo.delete(prompt_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Prompt não encontrado.")


@router.post("/{scope}/deactivate")
@inject
async def deactivate_prompt(
    scope: str,
    current_user: dict = Depends(prompt_managers),
    repo: PromptRepository = Depends(Provide[Container.prompt_repository]),
):
    _check_scope(scope)
    return await repo.deactivate(scope)


@router.post("/{scope}/reset")
@inject
async def reset_prompt(
    scope: str,
    current_user: dict = Depends(prompt_managers),
    repo: PromptRepository = Depends(Provide[Container.prompt_repository]),
):
    _check_scope(scope)
    return await repo.reset_to_default(scope)
