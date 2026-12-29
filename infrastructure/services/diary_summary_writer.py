"""Escreve o Resumo Diário com a IA. Usado pela conversa (manual) e pela geração automática."""
import asyncio
from typing import Optional

from core.interfaces.i_diary_summary import IDiarySummaryWriter
from core.interfaces.i_prompt_provider import IPromptProvider
from core.services.diary_summary_content import format_entries_block
from infrastructure.repositories.ai_usage_repository import AiUsageRepository
from infrastructure.services.anonymization_service import AnonymizationService, deanonymize
from infrastructure.services.gemini_service import GeminiService


class DiarySummaryWriter(IDiarySummaryWriter):
    def __init__(self, gemini: GeminiService, usage_repo: AiUsageRepository, prompts: IPromptProvider,
                 anonymization: AnonymizationService) -> None:
        self._gemini = gemini
        self._usage_repo = usage_repo
        self._prompts = prompts
        self._anonymization = anonymization

    async def write(self, student_id: str, entries: list[dict], message: str, instruction: str = "",
                    operation: str = "diary_summary_chat", user_id: Optional[str] = None,
                    username: Optional[str] = None) -> str:
        instruction = instruction.strip() or (await self._prompts.get("diary_summary"))
        # Nada de nome ou dado pessoal vai para a IA: diários, instrução e pergunta passam pelo cofre do aluno
        vault = await self._anonymization.vault(student_id)
        system_prompt = vault.scrub(
            f"{instruction}\n\nO aluno é citado como [ALUNO]; use exatamente esse pseudônimo.\n\n{format_entries_block(entries)}")
        text, usage = await asyncio.to_thread(
            self._gemini.generate_text_tracked, prompt=vault.scrub(message), system_instruction=system_prompt)
        await self._usage_repo.log(
            model=usage.model, operation=operation, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
            total_tokens=usage.total_tokens, duration_ms=usage.duration_ms, user_id=user_id, username=username,
        )
        text = deanonymize(text or "", vault)
        if not text.strip():
            raise ValueError("A IA devolveu uma resposta vazia")
        return text
