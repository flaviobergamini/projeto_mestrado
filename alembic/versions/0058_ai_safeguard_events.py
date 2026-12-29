"""contador de eventos de proteção da IA (ai_safeguard_events)

ARQUIVO RECONSTRUÍDO a partir da estrutura da tabela, porque o original não estava no repositório. Se o original
aparecer, ele deve SUBSTITUIR este (nunca coexistir), mantendo o mesmo `revision`. Antes de trocar, confira se ele faz
algo além de criar a tabela.

Revision ID: 0058_ai_safeguard_events
Revises: 0057_ai_off_by_default
Create Date: 2026-12-29 (data da reconstrução)
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0058_ai_safeguard_events'
down_revision: Union[str, Sequence[str], None] = '0057_ai_off_by_default'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'ai_safeguard_events',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('operation', sa.String(64), nullable=False),
        sa.Column('event', sa.String(48), nullable=False),
        sa.Column('count', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index('ix_ai_safeguard_events_operation', 'ai_safeguard_events', ['operation'])
    op.create_index('ix_ai_safeguard_events_event', 'ai_safeguard_events', ['event'])
    op.create_index('ix_ai_safeguard_events_created_at', 'ai_safeguard_events', ['created_at'])


def downgrade() -> None:
    op.drop_table('ai_safeguard_events')
