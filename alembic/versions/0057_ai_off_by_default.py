"""'Trabalhar com a IA' passa a vir DESMARCADO por padrão

Novas linhas nascem com ai_excluded = true. Nas existentes, as habilidades SEM estrela (as únicas que a IA de estrelas
avalia) ficam desmarcadas; as que já têm nota mantêm a marcação atual (resumos por IA continuam funcionando nelas).

Revision ID: 0057_ai_off_by_default
Revises: 0056_skill_score_confirmation
Create Date: 2026-12-04
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0057_ai_off_by_default'
down_revision: Union[str, Sequence[str], None] = '0056_skill_score_confirmation'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column('student_skill_scores', 'ai_excluded', server_default=sa.text('true'))
    op.execute("UPDATE student_skill_scores SET ai_excluded = true WHERE COALESCE(score, 0) = 0")


def downgrade() -> None:
    op.alter_column('student_skill_scores', 'ai_excluded', server_default=sa.text('false'))
