"""contagem das proteções sobre a resposta da IA

Revision ID: 0058_ai_safeguard_events
Revises: 0057_ai_off_by_default
Create Date: 2026-12-27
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
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('operation', sa.String(64), nullable=False),
        sa.Column('event', sa.String(48), nullable=False),
        sa.Column('count', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    for column in ('operation', 'event', 'created_at'):
        op.create_index(f'ix_ai_safeguard_events_{column}', 'ai_safeguard_events', [column])


def downgrade() -> None:
    op.drop_table('ai_safeguard_events')
