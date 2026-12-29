"""Geração automática do Resumo Diário: configuração do administrador e padrões."""

SETTINGS_KEY = "diary_summary_auto"
STATE_KEY = "diary_summary_auto_state"  # controle interno: última execução e resultado

SOURCES = ("school", "family", "both")

# Desligado até o administrador ativar. weekday: 0 = domingo ... 6 = sábado (igual ao JavaScript da tela).
DEFAULT_SETTINGS = {"enabled": False, "source": "both", "weekday": 0, "time": "23:00"}

PERIOD_DAYS = 7  # o resumo cobre os 7 dias que terminam no dia agendado
RUN_LEASE_MINUTES = 60  # execução interrompida (servidor reiniciou) pode ser retomada depois disso

AUTO_AUTHOR = "Automático"
AUTO_MESSAGE = "Gere o resumo dos registros selecionados."
