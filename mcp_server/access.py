"""Controle de acesso por módulo das ferramentas MCP, configurado na página de Administração (nível: sem acesso,
somente consulta ou consulta e alteração). Cada ferramenta confere o nível na hora da chamada."""
import functools
import logging
import time

from core.constants.mcp_access import MCP_ACCESS_SETTINGS_KEY, check_access, resolve_levels
from infrastructure.repositories.app_settings_repository import AppSettingsRepository
from core.constants.external_clients import stricter
from mcp_server.auth import client_levels_var
from mcp_server.context import get_db

logger = logging.getLogger(__name__)

_TTL_SECONDS = 10  # mudança feita pelo administrador vale em até 10 s, sem reiniciar o MCP server
_cache: tuple[float, dict[str, str]] | None = None


async def current_levels() -> dict[str, str]:
    global _cache
    if _cache and time.monotonic() - _cache[0] < _TTL_SECONDS:
        return _cache[1]
    stored = await AppSettingsRepository(get_db()).get(MCP_ACCESS_SETTINGS_KEY, {})
    _cache = (time.monotonic(), resolve_levels(stored))
    return _cache[1]


async def ensure_allowed(domain: str, tool: str) -> None:
    try:
        levels = await current_levels()
    except Exception as exc:  # sem ler a configuração não dá para garantir o nível: bloqueia
        logger.error("MCP: não foi possível ler os níveis de acesso: %s", exc)
        raise PermissionError("Não foi possível verificar o nível de acesso do MCP. Tente novamente.") from exc
    client_levels = client_levels_var.get()
    if client_levels is not None:  # chamada de cliente externo
        levels = stricter(levels, client_levels)
    denied = check_access(levels, domain, tool)
    if denied:
        logger.warning("MCP bloqueou %s (%s)", tool, domain)
        raise PermissionError(denied)


class GuardedMCP:
    """Faz as ferramentas de um módulo passarem pela checagem de nível, sem mudar os módulos de ferramentas:
    `students.register(GuardedMCP(mcp, "students"))`."""

    def __init__(self, mcp, domain: str) -> None:
        self._mcp, self._domain = mcp, domain

    def tool(self, *args, **kwargs):
        register = self._mcp.tool(*args, **kwargs)

        def decorator(fn):
            @functools.wraps(fn)  # mantém nome, docstring e assinatura (o MCP gera o schema a partir deles)
            async def guarded(*a, **kw):
                await ensure_allowed(self._domain, fn.__name__)
                return await fn(*a, **kw)
            return register(guarded)
        return decorator

    def __getattr__(self, name):
        return getattr(self._mcp, name)
