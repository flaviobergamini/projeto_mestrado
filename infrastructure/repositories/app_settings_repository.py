from datetime import datetime, timedelta

from core.interfaces.i_diary_summary import ISettingsStore
from infrastructure.database_context.database import Database
from infrastructure.models.app_setting import AppSetting


class AppSettingsRepository(ISettingsStore):
    def __init__(self, database: Database) -> None:
        self.database = database

    async def get(self, key: str, default: dict) -> dict:
        """Valor salvo mesclado sobre o padrão (chaves novas do padrão aparecem mesmo em configurações antigas)."""
        async with self.database.session() as session:
            row = await session.get(AppSetting, key)
        return {**default, **(row.value if row else {})}

    async def set(self, key: str, value: dict) -> dict:
        async with self.database.session() as session:
            row = await session.get(AppSetting, key)
            if row:
                row.value = value
            else:
                session.add(AppSetting(key=key, value=value))
            await session.commit()
        return value

    async def claim_run(self, key: str, slot: datetime, now: datetime, lease_minutes: int) -> bool:
        """A linha travada (FOR UPDATE) faz os outros processos esperarem e, em seguida, verem a reserva já feita."""
        async with self.database.session() as session:
            row = await session.get(AppSetting, key, with_for_update=True)
            if not row or not row.value.get("slot"):
                return False  # a linha nasce quando o administrador salva a configuração
            state = row.value
            done_until = datetime.fromisoformat(state["slot"])
            stuck = (state.get("status") == "running"
                     and now - datetime.fromisoformat(state["started_at"]) > timedelta(minutes=lease_minutes))
            if done_until > slot or (done_until == slot and not stuck):
                return False
            row.value = {**state, "slot": slot.isoformat(), "status": "running", "started_at": now.isoformat()}
            await session.commit()
        return True
