"""Persist immutable generation inputs for preference evaluation."""
from alembic import op
import sqlalchemy as sa

revision = 'a7b8c9d0e1f2'
down_revision = 'f6a7b8c9d0e1'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('think_guidances', sa.Column('generation_snapshot', sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table('think_guidances') as batch:
        batch.drop_column('generation_snapshot')
