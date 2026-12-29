"""Geração automática do Resumo Diário: configuração (admin) e execução no horário agendado.

O resumo manual continua igual. O automático é salvo sem autor (`author_user_id` nulo), e a tela o mostra como "Automático".
"""
import logging
from datetime import datetime, timedelta, timezone

from core.constants.diary_summary import (
    AUTO_AUTHOR, AUTO_MESSAGE, DEFAULT_SETTINGS, PERIOD_DAYS, RUN_LEASE_MINUTES, SETTINGS_KEY, SOURCES, STATE_KEY,
)
from core.interfaces.i_diary_summary import (
    IDiaryEntriesReader, IDiarySummaryRepository, IDiarySummaryWriter, ISettingsStore,
)
from core.kernel.result import Result
from core.services.diary_summary_schedule import last_slot, next_slot, valid_time

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AutoSummarySettingsUseCase:
    def __init__(self, settings: ISettingsStore, scheduler_active: bool = False) -> None:
        self.settings = settings
        self.scheduler_active = scheduler_active

    async def get(self, now: datetime | None = None) -> Result:
        config = await self.settings.get(SETTINGS_KEY, DEFAULT_SETTINGS)
        state = await self.settings.get(STATE_KEY, {})
        return Result.ok({
            **{k: config[k] for k in DEFAULT_SETTINGS},
            "next_run": next_slot(now or _utc_now(), config["weekday"], config["time"]).isoformat() if config["enabled"] else None,
            "last_run": state.get("result"),
            "scheduler_active": self.scheduler_active,
        })

    async def set(self, enabled: bool, source: str, weekday: int, time: str, now: datetime | None = None) -> Result:
        if source not in SOURCES:
            return Result.bad_request("Fonte inválida.")
        if weekday not in range(7):
            return Result.bad_request("Dia da semana inválido.")
        if not valid_time(time):
            return Result.bad_request("Horário inválido.")
        now = now or _utc_now()
        before = await self.settings.get(SETTINGS_KEY, DEFAULT_SETTINGS)
        if enabled and not (before["enabled"] and (before["weekday"], before["time"]) == (weekday, time)):
            # O horário que já passou conta como feito: ativar na terça não gera na hora o resumo do domingo anterior.
            state = await self.settings.get(STATE_KEY, {})
            await self.settings.set(STATE_KEY, {
                **state, "slot": last_slot(now, weekday, time).isoformat(), "status": "done"})
        await self.settings.set(SETTINGS_KEY, {"enabled": enabled, "source": source, "weekday": weekday, "time": time})
        return await self.get(now)


class RunAutoSummariesUseCase:
    """Chamado a cada minuto pelo agendador. Se o horário passou com o servidor parado, roda assim que ele voltar."""

    def __init__(self, settings: ISettingsStore, diaries: IDiaryEntriesReader, summaries: IDiarySummaryRepository,
                 writer: IDiarySummaryWriter) -> None:
        self.settings = settings
        self.diaries = diaries
        self.summaries = summaries
        self.writer = writer

    async def execute(self, now: datetime | None = None) -> Result:
        now = now or _utc_now()
        config = await self.settings.get(SETTINGS_KEY, DEFAULT_SETTINGS)
        if not config["enabled"]:
            return Result.ok(None)
        slot = last_slot(now, config["weekday"], config["time"])
        if not await self.settings.claim_run(STATE_KEY, slot, now, RUN_LEASE_MINUTES):
            return Result.ok(None)

        end = slot.date()
        start = end - timedelta(days=PERIOD_DAYS - 1)
        sources = ["school", "family"] if config["source"] == "both" else [config["source"]]
        students: set[str] = set()
        for source in sources:
            students |= set(await self.diaries.count_entries_by_student_in_range(source, start, end))

        counts = {"created": 0, "skipped": 0, "failed": 0}
        for student_id in sorted(students):
            try:
                counts[await self._summarize(student_id, sources, start, end)] += 1
            except Exception:  # a falha de um aluno não impede os outros
                logger.exception("Resumo automático falhou (student_id=%s)", student_id)
                counts["failed"] += 1

        result = {"at": now.isoformat(), "period_start": start.isoformat(), "period_end": end.isoformat(), **counts}
        # Relê o controle: o administrador pode ter mudado o horário durante a execução.
        state = await self.settings.get(STATE_KEY, {})
        await self.settings.set(STATE_KEY, {**state, "status": "done", "result": result})
        logger.info("Resumo automático: %s", counts)
        return Result.ok(result)

    async def _summarize(self, student_id: str, sources: list[str], start, end) -> str:
        entries: list[dict] = []
        for source in sources:
            entries += await self.diaries.list_by_student(student_id, source=source, date_from=start, date_to=end)
        # Registros que já estão em um resumo salvo (manual ou automático) não geram outro.
        covered = {ref.get("id") for s in await self.summaries.list_by_student(student_id) for ref in s["source_entries"]}
        if all(e["id"] in covered for e in entries):
            return "skipped"
        text = await self.writer.write(
            student_id, entries, AUTO_MESSAGE, operation="diary_summary_auto", username=AUTO_AUTHOR)
        await self.summaries.create(
            student_id=student_id, author_user_id=None, period_start=start.isoformat(), period_end=end.isoformat(),
            summary_text=text, source_entries=[{"type": e["source"], "id": e["id"], "date": e.get("diary_date")} for e in entries],
        )
        return "created"
