"""
Middleware de autenticação por API key para o transporte SSE do MCP server.

Para o transporte stdio (Claude Desktop / processo local), autenticação não é necessária
porque o processo já está no ambiente confiável do usuário.

Para o transporte SSE (HTTP), toda requisição deve incluir:
    Authorization: Bearer <MCP_SERVER_API_KEY>

Configure MCP_SERVER_API_KEY no .env do backend. Se não for definida, o servidor
SSE operará sem autenticação (não recomendado em produção).
"""
import contextvars
import hmac
import logging
import os
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

# Níveis do cliente externo da chamada em curso (None = chave global/administrativa). Lido por mcp_server.access.
client_levels_var: contextvars.ContextVar[dict | None] = contextvars.ContextVar("mcp_client_levels", default=None)

_TTL_SECONDS = 10  # cliente desativado ou chave rotacionada deixa de valer em até 10 s
_clients_cache: tuple[float, list[dict]] | None = None


async def _load_clients() -> list[dict]:
    global _clients_cache
    if _clients_cache and time.monotonic() - _clients_cache[0] < _TTL_SECONDS:
        return _clients_cache[1]
    from core.constants.external_clients import SETTINGS_KEY
    from infrastructure.repositories.app_settings_repository import AppSettingsRepository
    from mcp_server.context import get_db
    stored = await AppSettingsRepository(get_db()).get(SETTINGS_KEY, {"clients": []})
    _clients_cache = (time.monotonic(), stored.get("clients", []))
    return _clients_cache[1]


async def resolve_client(token: str) -> dict | None:
    """Cliente externo dono da chave (ativo), ou None. Falha de leitura = nenhum cliente (nega)."""
    from core.constants.external_clients import find_by_key
    try:
        return find_by_key(await _load_clients(), token)
    except Exception as exc:
        logger.error("MCP: não foi possível ler os clientes externos: %s", exc)
        return None


# Endpoints que não requerem autenticação
_PUBLIC_PATHS = {"/", "/health", "/ping", "/docs", "/openapi.json"}


class ApiKeyMiddleware(BaseHTTPMiddleware):
    """Valida o header Authorization: Bearer <key> em todas as rotas protegidas."""

    def __init__(self, app, api_key: str) -> None:
        super().__init__(app)
        self._key = api_key

    async def dispatch(self, request: Request, call_next):
        if request.url.path in _PUBLIC_PATHS:
            return await call_next(request)

        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return JSONResponse(
                {"error": "Não autorizado", "detail": "Header Authorization: Bearer <key> é obrigatório."},
                status_code=401,
            )

        provided_key = auth_header[len("Bearer "):]
        if hmac.compare_digest(provided_key.encode(), self._key.encode()):
            client_levels_var.set(None)  # chave global: só vale o nível global do MCP
            return await call_next(request)

        client = await resolve_client(provided_key)
        if client is None:
            return JSONResponse(
                {"error": "Não autorizado", "detail": "API key inválida."},
                status_code=401,
            )
        client_levels_var.set(client["levels"])  # cliente externo: vale o mais restrito entre o global e o dele
        return await call_next(request)


def get_api_key() -> str:
    """Lê a chave de API do ambiente."""
    return os.getenv("MCP_SERVER_API_KEY", "")
