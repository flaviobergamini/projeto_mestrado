"""Portas da geração automática do Resumo Diário."""
from abc import ABC, abstractmethod
from datetime import date, datetime
from typing import Optional


class IDiarySummaryWriter(ABC):
    @abstractmethod
    async def write(self, student_id: str, entries: list[dict], message: str, instruction: str = "",
                    operation: str = "diary_summary_chat", user_id: Optional[str] = None,
                    username: Optional[str] = None) -> str:
        """Texto do resumo escrito pela IA. Anonimiza o envio, registra o consumo e devolve com os nomes reais."""


class IDiaryEntriesReader(ABC):
    @abstractmethod
    async def count_entries_by_student_in_range(self, source: str, date_from: Optional[date] = None,
                                                date_to: Optional[date] = None) -> dict[str, int]:
        ...

    @abstractmethod
    async def list_by_student(self, student_id: str, source: Optional[str] = None, date_from: Optional[date] = None,
                              date_to: Optional[date] = None) -> list[dict]:
        ...


class IDiarySummaryRepository(ABC):
    @abstractmethod
    async def create(self, student_id: str, author_user_id: Optional[str], period_start: Optional[str],
                     period_end: Optional[str], summary_text: str, source_entries: list) -> dict:
        ...

    @abstractmethod
    async def list_by_student(self, student_id: str) -> list[dict]:
        ...


class ISettingsStore(ABC):
    @abstractmethod
    async def get(self, key: str, default: dict) -> dict:
        ...

    @abstractmethod
    async def set(self, key: str, value: dict) -> dict:
        ...

    @abstractmethod
    async def claim_run(self, key: str, slot: datetime, now: datetime, lease_minutes: int) -> bool:
        """Reserva a execução do horário `slot`. Só um processo consegue, mesmo com vários rodando ao mesmo tempo."""
