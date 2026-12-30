import logging

from core.interfaces.i_safeguard_log import ISafeguardLog
from infrastructure.database_context.database import Database
from infrastructure.models.ai_safeguard_event import AiSafeguardEvent

logger = logging.getLogger(__name__)


class SafeguardLogRepository(ISafeguardLog):
    def __init__(self, database: Database):
        self._db = database

    async def record(self, operation: str, event: str, count: int = 1) -> None:
        if count <= 0:
            return
        try:
            async with self._db.session() as session:
                session.add(AiSafeguardEvent(operation=operation, event=event, count=count))
                await session.commit()
        except Exception:
            logger.warning("Registro de proteção da IA falhou (%s/%s)", operation, event, exc_info=True)
