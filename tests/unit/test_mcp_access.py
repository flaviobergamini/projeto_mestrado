"""Nível de acesso do MCP server por módulo: catálogo completo, regra de bloqueio e ferramentas protegidas."""
import asyncio
import importlib
import inspect
import sys
import types

import pytest

from core.constants.mcp_access import MCP_DOMAINS, check_access, is_write_tool, resolve_levels

class FakeMCP:
    """Imita só o `@mcp.tool()` do FastMCP (a biblioteca `mcp` 2.x não tem mais `mcp.server.fastmcp`)."""

    def __init__(self) -> None:
        self.tools: dict = {}

    def tool(self, *args, **kwargs):
        def register(fn):
            self.tools[fn.__name__] = fn
            return fn
        return register


try:  # os módulos de ferramentas importam FastMCP só para tipar; a `mcp` 2.x não tem mais esse módulo
    import mcp.server.fastmcp  # noqa: F401
except ModuleNotFoundError:
    _stub = types.ModuleType("mcp.server.fastmcp")
    _stub.FastMCP = FakeMCP
    sys.modules["mcp.server.fastmcp"] = _stub


MODULE_OF = {"links": "vinculos"}  # módulo de ferramentas com nome diferente do módulo de acesso


def test_default_keeps_everything_allowed():
    assert set(resolve_levels(None).values()) == {"write"}
    assert resolve_levels({"students": "banana", "pei": "read"})["students"] == "write"  # valor inválido = padrão


def test_read_blocks_only_tools_that_change_data():
    levels = resolve_levels({"students": "read", "pei": "none"})
    assert check_access(levels, "students", "listar_alunos") is None
    assert check_access(levels, "students", "obter_aluno") is None
    for tool in ("criar_aluno", "atualizar_aluno", "deletar_aluno"):
        assert check_access(levels, "students", tool)
    assert check_access(levels, "pei", "listar_peis_salvos")  # sem acesso: nem consulta
    assert check_access(levels, "schools", "deletar_escola") is None  # outro módulo segue no padrão
    assert is_write_tool("gerar_pei") and is_write_tool("enviar_mensagem_rag") and not is_write_tool("listar_municipios")


def _registered_tools(domain: str, wrap) -> dict:
    """Registra as ferramentas do módulo e devolve {nome: função registrada}."""
    mcp = FakeMCP()
    importlib.import_module(f"mcp_server.tools.{MODULE_OF.get(domain, domain)}").register(wrap(mcp, domain))
    return mcp.tools


def test_catalog_lists_exactly_the_tools_of_each_module():
    from mcp_server.access import GuardedMCP
    for domain, tools in MCP_DOMAINS.items():
        assert set(_registered_tools(domain, GuardedMCP)) == set(tools), domain


def test_guard_blocks_write_tools_and_keeps_the_tool_schema(monkeypatch):
    from mcp_server import access
    from mcp_server.access import GuardedMCP

    async def levels():
        return resolve_levels({"students": "read"})
    monkeypatch.setattr(access, "current_levels", levels)

    tools = _registered_tools("students", GuardedMCP)
    assert "aluno_id" in inspect.signature(tools["obter_aluno"]).parameters  # a assinatura (usada para o schema) continua a original
    with pytest.raises(PermissionError, match="somente consulta"):
        asyncio.run(tools["deletar_aluno"](aluno_id="x"))


def test_guard_blocks_everything_when_module_is_off(monkeypatch):
    from mcp_server import access
    from mcp_server.access import GuardedMCP

    async def levels():
        return resolve_levels({"students": "none"})
    monkeypatch.setattr(access, "current_levels", levels)
    with pytest.raises(PermissionError, match="desativado"):
        asyncio.run(_registered_tools("students", GuardedMCP)["listar_alunos"]())


def test_guard_fails_closed_when_settings_cannot_be_read(monkeypatch):
    from mcp_server import access
    from mcp_server.access import GuardedMCP

    async def broken():
        raise RuntimeError("banco fora")
    monkeypatch.setattr(access, "current_levels", broken)
    with pytest.raises(PermissionError, match="verificar o nível"):
        asyncio.run(_registered_tools("students", GuardedMCP)["listar_alunos"]())
