from abc import ABC, abstractmethod


class ISafeguardLog(ABC):
    """Contagem de quando as proteções sobre a resposta da IA agem. Sem texto e sem identificação de aluno."""

    @abstractmethod
    async def record(self, operation: str, event: str, count: int = 1) -> None:
        """Registra `count` ocorrências; 0 é ignorado. Falha de registro nunca interrompe a geração."""
