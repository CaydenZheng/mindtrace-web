"""add: history_snippets column to echos (回响历史片段落库, W2.5 bug②)

Revision ID: b7e9a1c2d3f4
Revises: c1a2b3c4d5e6
Create Date: 2026-08-04

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7e9a1c2d3f4'
down_revision: Union[str, None] = 'c1a2b3c4d5e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # AI 已生成 history_snippets（历史片段列表）但模型未存储，本迁移补齐列
    op.add_column('echos', sa.Column('history_snippets', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('echos', 'history_snippets')
