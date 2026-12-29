"""Horário da geração automática do Resumo Diário (lógica pura)."""
import re
from datetime import datetime, timedelta, timezone

# Fuso fixo de Brasília: o Brasil não tem horário de verão desde 2019, e o Windows não traz a base de fusos.
BRASILIA = timezone(timedelta(hours=-3))

_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def valid_time(value: str) -> bool:
    return bool(_TIME.match(value or ""))


def last_slot(now: datetime, weekday: int, time: str) -> datetime:
    """Último horário agendado que já chegou (igual ou anterior a `now`). weekday: 0 = domingo."""
    local = now.astimezone(BRASILIA)
    hour, minute = map(int, time.split(":"))
    today = local.isoweekday() % 7
    slot = (local - timedelta(days=(today - weekday) % 7)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return slot if slot <= local else slot - timedelta(days=7)


def next_slot(now: datetime, weekday: int, time: str) -> datetime:
    return last_slot(now, weekday, time) + timedelta(days=7)
