"""Agendador interno: a cada minuto pergunta se há tarefa no horário (hoje, só o resumo automático dos diários).

Cada processo do servidor tem o seu laço; a reserva no banco (`claim_run`) garante que só um execute.
"""
import asyncio
import logging
from typing import Awaitable, Callable

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 60


async def run_forever(job: Callable[[], Awaitable], interval: float = INTERVAL_SECONDS) -> None:
    while True:
        try:
            await job()
        except Exception:  # banco fora do ar etc.: tenta de novo no próximo minuto
            logger.exception("Falha no agendador")
        await asyncio.sleep(interval)
