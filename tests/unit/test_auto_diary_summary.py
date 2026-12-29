"""Resumo Diário automático: horário, configuração, execução e reserva entre processos. Sem banco nem IA reais."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import core.kernel.container  # noqa: F401 (primeiro: evita import circular com os use cases)
from core.constants.diary_summary import STATE_KEY
from core.services.diary_summary_content import format_entries_block
from core.services.diary_summary_schedule import BRASILIA, last_slot, next_slot, valid_time
from core.use_case.diary_summary.auto_summary_use_cases import AutoSummarySettingsUseCase, RunAutoSummariesUseCase
from infrastructure.repositories.app_settings_repository import AppSettingsRepository
from infrastructure.services.scheduler import run_forever

# 2026-12-27 é domingo
SUNDAY_23H = datetime(2026, 12, 27, 23, 0, tzinfo=BRASILIA)


def run(coro):
    return asyncio.run(coro)


class Row:
    def __init__(self, value):
        self.value = value


class FakeDatabase:
    """Imita a sessão do SQLAlchemy sobre um dicionário, para usar o repositório de verdade."""

    def __init__(self):
        self.rows = {}

    def session(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, model, key, with_for_update=False):
        return self.rows.get(key)

    def add(self, row):
        self.rows[row.key] = row

    async def commit(self):
        pass


def entry(entry_id, source="school", day="2026-12-23", **extra):
    return {"id": entry_id, "source": source, "diary_date": day, "open_observation": "Texto fictício.", **extra}


class FakeDiaries:
    def __init__(self, by_student):
        self.by_student = by_student
        self.ranges = []

    async def count_entries_by_student_in_range(self, source, date_from=None, date_to=None):
        self.ranges.append((source, date_from.isoformat(), date_to.isoformat()))
        counts = {sid: len([e for e in items if e["source"] == source]) for sid, items in self.by_student.items()}
        return {sid: n for sid, n in counts.items() if n}

    async def list_by_student(self, student_id, source=None, date_from=None, date_to=None):
        return [e for e in self.by_student[student_id] if e["source"] == source]


class FakeSummaries:
    def __init__(self, saved=None):
        self.saved = saved or {}
        self.created = []

    async def list_by_student(self, student_id):
        return self.saved.get(student_id, []) + [c for c in self.created if c["student_id"] == student_id]

    async def create(self, **data):
        self.created.append(data)
        return data


class FakeWriter:
    def __init__(self, fail_for=()):
        self.calls = []
        self.fail_for = fail_for

    async def write(self, student_id, entries, message, **kwargs):
        self.calls.append((student_id, [e["id"] for e in entries], kwargs))
        if student_id in self.fail_for:
            raise RuntimeError("IA fora do ar")
        return f"Resumo de {student_id}"


def build(by_student, saved=None, fail_for=()):
    settings = AppSettingsRepository(FakeDatabase())
    summaries, writer, diaries = FakeSummaries(saved), FakeWriter(fail_for), FakeDiaries(by_student)
    return settings, summaries, writer, diaries, RunAutoSummariesUseCase(settings, diaries, summaries, writer)


async def activate(settings, source="both", now=SUNDAY_23H - timedelta(days=2), weekday=0, time="23:00", enabled=True):
    return await AutoSummarySettingsUseCase(settings).set(enabled, source, weekday, time, now=now)


# ---- horário

@pytest.mark.parametrize("now, expected", [
    (SUNDAY_23H, SUNDAY_23H),
    (SUNDAY_23H - timedelta(minutes=1), SUNDAY_23H - timedelta(days=7)),
    (SUNDAY_23H + timedelta(days=6), SUNDAY_23H),
    (datetime(2026, 12, 28, 2, 0, tzinfo=timezone.utc), SUNDAY_23H),  # 23h de domingo em Brasília = 2h de segunda em UTC
])
def test_last_slot(now, expected):
    assert last_slot(now, 0, "23:00") == expected


def test_next_slot_on_another_weekday():
    assert next_slot(SUNDAY_23H, 5, "18:30") == datetime(2027, 1, 1, 18, 30, tzinfo=BRASILIA)


@pytest.mark.parametrize("value, ok", [("23:00", True), ("00:05", True), ("24:00", False), ("9:00", False), ("", False), ("12:60", False)])
def test_valid_time(value, ok):
    assert valid_time(value) is ok


# ---- configuração

def test_default_is_off():
    value = run(AutoSummarySettingsUseCase(AppSettingsRepository(FakeDatabase())).get()).value
    assert (value["enabled"], value["source"], value["weekday"], value["time"]) == (False, "both", 0, "23:00")
    assert value["next_run"] is None and value["last_run"] is None


@pytest.mark.parametrize("source, weekday, time", [("therapy", 0, "23:00"), ("both", 7, "23:00"), ("both", 0, "25:00")])
def test_invalid_settings_are_refused(source, weekday, time):
    settings = AppSettingsRepository(FakeDatabase())
    assert run(activate(settings, source=source, weekday=weekday, time=time)).is_bad_request
    assert settings.database.rows == {}


# ---- execução

def test_off_does_nothing():
    _, summaries, writer, _, use_case = build({"a": [entry("1")]})
    assert run(use_case.execute(SUNDAY_23H)).value is None
    assert writer.calls == [] and summaries.created == []


def test_runs_once_at_the_scheduled_time():
    settings, summaries, writer, diaries, use_case = build({"a": [entry("1"), entry("2", "family")]})

    async def scenario():
        await activate(settings)
        before = await use_case.execute(SUNDAY_23H - timedelta(minutes=1))
        on_time = await use_case.execute(SUNDAY_23H)
        after = await use_case.execute(SUNDAY_23H + timedelta(minutes=1))
        return before.value, on_time.value, after.value, (await AutoSummarySettingsUseCase(settings).get(SUNDAY_23H)).value

    before, on_time, after, screen = run(scenario())
    assert before is None and after is None
    assert (on_time["created"], on_time["skipped"], on_time["failed"]) == (1, 0, 0)
    assert diaries.ranges[0] == ("school", "2026-12-21", "2026-12-27")
    created = summaries.created[0]
    assert created["author_user_id"] is None
    assert (created["period_start"], created["period_end"]) == ("2026-12-21", "2026-12-27")
    assert created["source_entries"] == [
        {"type": "school", "id": "1", "date": "2026-12-23"}, {"type": "family", "id": "2", "date": "2026-12-23"}]
    assert writer.calls[0][2]["operation"] == "diary_summary_auto"
    assert screen["last_run"] == on_time
    assert screen["next_run"] == (SUNDAY_23H + timedelta(days=7)).isoformat()


@pytest.mark.parametrize("source, expected", [("school", ["1"]), ("family", ["2"]), ("both", ["1", "2"])])
def test_uses_only_the_chosen_source(source, expected):
    settings, _, writer, _, use_case = build({"a": [entry("1"), entry("2", "family")]})
    run(activate(settings, source=source))
    run(use_case.execute(SUNDAY_23H))
    assert writer.calls[0][1] == expected


def test_runs_late_when_the_server_was_down_and_keeps_the_period():
    settings, summaries, _, _, use_case = build({"a": [entry("1")]})
    run(activate(settings))
    run(use_case.execute(SUNDAY_23H + timedelta(hours=9)))
    assert summaries.created[0]["period_end"] == "2026-12-27"


def test_turning_on_after_the_time_waits_for_the_next_week():
    settings, summaries, _, _, use_case = build({"a": [entry("1")]})
    run(activate(settings, now=SUNDAY_23H + timedelta(days=2)))
    run(use_case.execute(SUNDAY_23H + timedelta(days=2)))
    assert summaries.created == []
    run(use_case.execute(SUNDAY_23H + timedelta(days=7)))
    assert len(summaries.created) == 1


def test_changing_only_the_source_does_not_cancel_a_pending_run():
    settings, summaries, _, _, use_case = build({"a": [entry("1")]})
    run(activate(settings))
    run(activate(settings, source="school", now=SUNDAY_23H + timedelta(seconds=30)))
    run(use_case.execute(SUNDAY_23H + timedelta(minutes=1)))
    assert len(summaries.created) == 1


def test_entries_already_summarized_are_skipped():
    saved = {"a": [{"source_entries": [{"id": "1"}]}], "b": [{"source_entries": [{"id": "3"}]}]}
    settings, summaries, writer, _, use_case = build({"a": [entry("1")], "b": [entry("3"), entry("4")]}, saved)
    run(activate(settings))
    result = run(use_case.execute(SUNDAY_23H)).value
    assert (result["created"], result["skipped"]) == (1, 1)
    assert [c[0] for c in writer.calls] == ["b"]


def test_one_failure_does_not_stop_the_others():
    settings, summaries, _, _, use_case = build({"a": [entry("1")], "b": [entry("2")]}, fail_for=("a",))
    run(activate(settings))
    result = run(use_case.execute(SUNDAY_23H)).value
    assert (result["created"], result["failed"]) == (1, 1)
    assert [c["student_id"] for c in summaries.created] == ["b"]


# ---- reserva entre processos

def test_only_one_process_claims_the_slot_and_a_stuck_run_is_resumed():
    settings = AppSettingsRepository(FakeDatabase())
    run(activate(settings))

    def claim(now):
        return run(settings.claim_run(STATE_KEY, SUNDAY_23H, now, 60))

    assert claim(SUNDAY_23H) is True
    assert claim(SUNDAY_23H) is False
    assert claim(SUNDAY_23H + timedelta(minutes=59)) is False
    assert claim(SUNDAY_23H + timedelta(minutes=61)) is True


def test_claim_without_saved_settings_is_refused():
    assert run(AppSettingsRepository(FakeDatabase()).claim_run(STATE_KEY, SUNDAY_23H, SUNDAY_23H, 60)) is False


def test_scheduler_survives_an_error():
    calls = []

    async def job():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("banco fora do ar")
        if len(calls) == 3:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        run(run_forever(job, interval=0))
    assert len(calls) == 3


# ---- texto enviado à IA

def test_each_answer_goes_with_the_question_of_its_diary():
    text = format_entries_block([
        entry("1", completed_activities="Sim", had_lunch="Não", question_labels={"had_lunch": "Comeu a merenda?"},
              custom_answers=[{"key": "x", "label": "Usou o fone?", "answer": "Sim"}]),
        entry("2", "family", completed_activities="Não", absence_reason=None),
        entry("3", presence="Ausente", absence_reason="consulta"),
    ])
    assert "Comeu a merenda? Não; Realizou as atividades propostas? Sim; Usou o fone? Sim" in text
    assert "Seguiu a rotina combinada? Não" in text
    assert "Presença: Ausente (motivo: consulta)" in text
