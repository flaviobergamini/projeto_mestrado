"""estrelas: origem (IA ou professor), justificativa e confirmação

Só as notas CONFIRMADAS entram nas relações. As notas que já existiam (> 0) são consideradas confirmadas, para nada
sumir da tela de Relações.

Revision ID: 0056_skill_score_confirmation
Revises: 0055_skill_base
Create Date: 2026-12-04
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0056_skill_score_confirmation'
down_revision: Union[str, Sequence[str], None] = '0055_skill_base'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('student_skill_scores', sa.Column('score_source', sa.String(10), nullable=True))  # ai | teacher
    op.add_column('student_skill_scores', sa.Column('score_justification', sa.Text(), nullable=True))  # cifrado
    op.add_column('student_skill_scores', sa.Column('score_confirmed', sa.Boolean(), nullable=False, server_default='false'))
    op.execute("UPDATE student_skill_scores SET score_confirmed = true, score_source = 'teacher' WHERE score > 0")


def downgrade() -> None:
    for col in ('score_confirmed', 'score_justification', 'score_source'):
        op.drop_column('student_skill_scores', col)
