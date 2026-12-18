"""Fontes de contexto configuráveis pelo administrador, por escopo de prompt (além do plano por habilidade).
Salvas em app_settings na chave `ai_sources_<escopo>`; sem configuração vale o padrão."""
from core.constants.functional_profile import DEFAULT_SOURCES as FP_DEFAULT

SCOPE_SOURCES = {
    "skill_scores": {
        "options": ["student", "school", "case_study", "functional_profile", "kanban_progress", "diary_summary"],
        "default": ["student", "case_study", "functional_profile", "kanban_progress", "diary_summary"],
    },
    "functional_profile": {
        "options": list(FP_DEFAULT),
        "default": list(FP_DEFAULT),
    },
}


def settings_key(scope: str) -> str:
    return f"ai_sources_{scope}"


def resolve_sources(scope: str, stored) -> list[str]:
    """Fontes salvas (só as válidas, na ordem das opções); sem nada válido, o padrão do escopo."""
    cfg = SCOPE_SOURCES[scope]
    chosen = [s for s in cfg["options"] if s in (stored or [])]
    return chosen or list(cfg["default"])
