"""Track complete echo inputs; NULL marks unknown legacy dependencies."""
from alembic import op
import sqlalchemy as sa

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("echos", sa.Column("input_record_ids", sa.JSON(none_as_null=True), nullable=True))


def downgrade():
    with op.batch_alter_table("echos") as batch:
        batch.drop_column("input_record_ids")
