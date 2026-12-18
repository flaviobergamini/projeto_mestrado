"""Nível de acesso do MCP server por módulo: sem acesso, somente consultar (listar/obter) ou consultar e alterar.

O MCP server tem uma única identidade (a chave de API), então o nível vale para quem o usa, por módulo de ferramentas, e
não por perfil de usuário. A configuração fica em `app_settings` (chave `mcp_access`), editada na página de
Administração e lida pelo MCP server a cada poucos segundos.

O catálogo abaixo precisa listar todas as ferramentas de `mcp_server/tools` (um teste confere).
"""

MCP_ACCESS_SETTINGS_KEY = "mcp_access"
NONE, READ, WRITE = "none", "read", "write"
LEVELS = (NONE, READ, WRITE)
DEFAULT_LEVEL = WRITE  # o comportamento de antes: nada muda até o administrador restringir

# módulo -> ferramentas (nomes exatos das ferramentas MCP)
MCP_DOMAINS: dict[str, tuple[str, ...]] = {
    "students": ("listar_alunos", "obter_aluno", "criar_aluno", "atualizar_aluno", "deletar_aluno"),
    "diary": ("listar_alunos_com_diario", "listar_entradas_diario", "obter_entrada_diario", "criar_entrada_diario",
              "atualizar_entrada_diario", "deletar_entrada_diario", "obter_professores_vinculados"),
    "pdi": ("listar_pdis", "listar_pdis_por_aluno", "obter_pdi", "criar_pdi", "atualizar_disciplinas_pdi", "deletar_pdi"),
    "case_study": ("listar_estudos_caso", "listar_estudos_caso_por_aluno", "obter_estudo_caso", "criar_estudo_caso",
                   "atualizar_estudo_caso", "deletar_estudo_caso"),
    "chat": ("enviar_mensagem_rag", "listar_sessoes_chat", "obter_mensagens_chat", "deletar_sessao_chat"),
    "pei": ("gerar_pei", "listar_peis_salvos", "obter_pei_salvo", "deletar_pei_salvo"),
    "schools": ("listar_escolas", "obter_escola", "criar_escola", "atualizar_escola", "deletar_escola"),
    "teachers": ("listar_professores", "obter_professor", "criar_professor", "atualizar_professor", "deletar_professor"),
    "links": ("listar_alunos_com_vinculos", "listar_professores_vinculaveis", "definir_vinculos_aluno"),
    "users": ("listar_usuarios", "obter_usuario", "atualizar_perfil_usuario", "listar_municipios"),
    "ai_usage": ("obter_resumo_uso_ia", "listar_logs_uso_ia", "obter_status_rate_limits"),
}


def is_write_tool(tool: str) -> bool:
    """Consultas começam com listar_/obter_; qualquer outra (criar, atualizar, deletar, definir, gerar, enviar) altera dados."""
    return not tool.startswith(("listar_", "obter_"))


def resolve_levels(stored: dict | None) -> dict[str, str]:
    """Configuração salva + padrão: módulo ausente ou com valor inválido vale o padrão."""
    stored = stored or {}
    return {d: (stored.get(d) if stored.get(d) in LEVELS else DEFAULT_LEVEL) for d in MCP_DOMAINS}


def check_access(levels: dict[str, str], domain: str, tool: str) -> str | None:
    """None se a ferramenta pode rodar; senão a mensagem de bloqueio."""
    level = levels.get(domain, DEFAULT_LEVEL)
    if level == NONE:
        return f"Acesso do MCP ao módulo '{domain}' está desativado pelo administrador."
    if level == READ and is_write_tool(tool):
        return f"Acesso do MCP ao módulo '{domain}' é somente consulta: a ferramenta '{tool}' altera dados e foi bloqueada."
    return None
