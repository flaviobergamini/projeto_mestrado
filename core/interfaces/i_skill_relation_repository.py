from abc import ABC, abstractmethod
from typing import Callable, Optional


class SkillRelationError(Exception):
    """Regra violada ao criar/alterar uma relação (mensagem em português para o usuário)."""


class ISkillRelationRepository(ABC):
    """Persistência do grafo de relações: UM documento JSON por aluno + habilidade finalística.

    Documento: {"schema": 1, "related": [{"id", "skill_id", "direction": "both"|"out"|"in", "origin": "ai"|"manual", "reason", "x", "y"}]}
    Só estrutura; estrelas e observações são lidas das notas do aluno na hora de montar a visão."""

    @abstractmethod
    async def overview(self, student_id: str, filters: Optional[dict] = None) -> list[dict]:
        """Habilidades do aluno com 1 a 4 estrelas, com a marca de finalística, o nº de relações visíveis e a data da nota.
        `filters` (todos opcionais, combinados com E): q, stars, purpose ("base"|"finalistic"), area, date_from, date_to (date)."""

    @abstractmethod
    async def areas(self, student_id: str) -> list[str]:
        """Áreas de atuação distintas das habilidades listadas em `overview` (sem filtros), em ordem alfabética."""

    @abstractmethod
    async def get_document(self, student_id: str, skill_id: str) -> tuple[dict, int]:
        """(documento, revisão). Sem documento ainda: ({"schema": 1, "related": []}, 0)."""

    @abstractmethod
    async def mutate(self, student_id: str, skill_id: str, change: Callable[[dict], None], user: dict) -> tuple[dict, int]:
        """Aplica `change(documento)` de forma atômica (trava a linha), sobe a revisão e devolve (documento, revisão).
        `change` pode levantar SkillRelationError para abortar sem gravar."""

    @abstractmethod
    async def find_skill_of_relation(self, student_id: str, relation_id: str) -> Optional[str]:
        """skill_id (finalística) do documento que contém a relação."""

    @abstractmethod
    async def skill_info(self, student_id: str, skill_id: str) -> Optional[dict]: ...

    @abstractmethod
    async def skill_briefs(self, student_id: str, skill_ids: list[str]) -> dict[str, dict]:
        """{skill_id: {id, code, grade, area, description, score, observation}} com a nota ATUAL do aluno."""

    @abstractmethod
    async def plan_adaptations(self, student_id: str, skill_id: str) -> list[dict]:
        """Adaptações do plano da habilidade (finalística): [{id, adaptation, justification, actions: [{id, action}]}]."""

    @abstractmethod
    async def save_finalistic_adaptation(self, student_id: str, skill_id: str, group_id: Optional[str], adaptation: str,
                                         justification: str, actions: list[str]) -> str:
        """Grava UMA adaptação no plano da finalística (atualiza a de `group_id`, senão cria) e devolve o id dela."""

    @abstractmethod
    async def replace_adaptations(self, student_id: str, skill_id: str, groups: list[dict]) -> list[dict]:
        """Substitui as adaptações do plano da finalística pela lista editada (mantém ids e responsáveis das que já
        existiam; as novas ganham id e o responsável padrão) e devolve a lista gravada."""

    @abstractmethod
    async def clear_adaptations(self, student_id: str, skill_id: str, user: dict) -> int:
        """Apaga TODAS as adaptações do plano da finalística (registrando no histórico) e devolve quantas eram."""

    @abstractmethod
    async def candidates(self, student_id: str, exclude_skill_id: str) -> list[dict]:
        """Candidatas da IA: habilidades do aluno com estrelas (1 a 5) ou com observação, com a observação de cada uma."""
