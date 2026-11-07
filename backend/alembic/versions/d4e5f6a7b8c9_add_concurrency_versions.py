"""Version active records, guidance and profile inputs for atomic publication."""
from alembic import op
import sqlalchemy as sa

revision = "d4e5f6a7b8c9"
down_revision = "b7e9a1c2d3f4"
branch_labels = None
depends_on = None


def upgrade():
    for table, names in (
        ("records", ("revision", "guidance_generation", "echo_generation")),
        ("think_guidances", ("revision",)),
        ("users", ("data_revision",)),
    ):
        for name in names:
            op.add_column(table, sa.Column(name, sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    for table, names in (
        ("records", ("revision", "guidance_generation", "echo_generation")),
        ("think_guidances", ("revision",)),
        ("users", ("data_revision",)),
    ):
        with op.batch_alter_table(table) as batch:
            for name in names:
                batch.drop_column(name)
