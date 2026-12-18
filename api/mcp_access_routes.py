"""Nível de acesso do MCP server por módulo (somente administrador). O MCP server lê esta configuração a cada chamada."""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from dependency_injector.wiring import inject, Provide

from api.dependencies import require_roles
from core.constants.mcp_access import (
    DEFAULT_LEVEL, LEVELS, MCP_ACCESS_SETTINGS_KEY, MCP_DOMAINS, is_write_tool, resolve_levels,
)
from core.kernel.container import Container
from infrastructure.repositories.app_settings_repository import AppSettingsRepository

router = APIRouter(prefix="/mcp-access", tags=["MCP Access"])


class McpAccessBody(BaseModel):
    levels: dict[str, str]  # {módulo: "none" | "read" | "write"}


async def _current(repo: AppSettingsRepository) -> dict:
    return {
        "levels": resolve_levels(await repo.get(MCP_ACCESS_SETTINGS_KEY, {})),
        "default": DEFAULT_LEVEL,
        "domains": [{"key": d, "tools": [{"name": t, "write": is_write_tool(t)} for t in tools]} for d, tools in MCP_DOMAINS.items()],
    }


@router.get("")
@inject
async def get_mcp_access(
    current_user: dict = Depends(require_roles("admin")),
    repo: AppSettingsRepository = Depends(Provide[Container.app_settings_repository]),
):
    """Nível de cada módulo do MCP server e as ferramentas de cada um (quais só consultam e quais alteram dados)."""
    return await _current(repo)


@router.put("")
@inject
async def save_mcp_access(
    body: McpAccessBody,
    current_user: dict = Depends(require_roles("admin")),
    repo: AppSettingsRepository = Depends(Provide[Container.app_settings_repository]),
):
    unknown = [d for d in body.levels if d not in MCP_DOMAINS]
    invalid = [v for v in body.levels.values() if v not in LEVELS]
    if unknown or invalid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Módulo ou nível inválido. Níveis: {', '.join(LEVELS)}.")
    saved = {**resolve_levels(await repo.get(MCP_ACCESS_SETTINGS_KEY, {})), **body.levels}
    await repo.set(MCP_ACCESS_SETTINGS_KEY, saved)
    return await _current(repo)


@router.delete("")
@inject
async def reset_mcp_access(
    current_user: dict = Depends(require_roles("admin")),
    repo: AppSettingsRepository = Depends(Provide[Container.app_settings_repository]),
):
    """Volta todos os módulos ao padrão (consulta e alteração)."""
    await repo.set(MCP_ACCESS_SETTINGS_KEY, {})
    return await _current(repo)
