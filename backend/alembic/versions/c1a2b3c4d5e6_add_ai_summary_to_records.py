"""add_ai_summary_to_records

Revision ID: c1a2b3c4d5e6
Revises: 6b44322dc4b0
Create Date: 2026-08-03 10:00:00.000000

长记录 AI 概述缓存列（P0-1 分段概述管线）
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c1a2b3c4d5e6'
down_revision: Union[str, None] = '6b44322dc4b0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('records', sa.Column('ai_summary', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('records', 'ai_summary')
