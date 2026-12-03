"""Project evaluation workbench."""

import sqlalchemy as sa
from alembic import op

revision = "b9e1a2d3f406"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "evaluation_assets",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("owner_id", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("parent_id", sa.String(), sa.ForeignKey("evaluation_assets.id")),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("owner_id", sa.String(), nullable=False),
        sa.Column("operation_id", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
        sa.Column("requested", sa.JSON(), nullable=False),
        sa.Column("provider_calls", sa.Integer(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("worker_token", sa.String()),
        sa.Column("lease_until", sa.Integer()),
        sa.Column("result", sa.JSON()),
        sa.Column("error", sa.String()),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.UniqueConstraint("owner_id", "operation_id"),
    )
    op.create_table(
        "evaluation_tasks",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("run_id", sa.String(), sa.ForeignKey("evaluation_runs.id"), nullable=False),
        sa.Column("task_key", sa.String(), nullable=False),
        sa.Column("stage", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.UniqueConstraint("run_id", "task_key"),
    )
    op.create_table(
        "evaluation_regressions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("owner_id", sa.String(), nullable=False),
        sa.Column("error_code", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_table(
        "evaluation_attempts",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("task_id", sa.String(), sa.ForeignKey("evaluation_tasks.id"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("response", sa.Text()),
        sa.Column("error_code", sa.String()),
        sa.Column("error_detail", sa.Text()),
        sa.Column("trace", sa.JSON()),
        sa.Column("regression_id", sa.String(), sa.ForeignKey("evaluation_regressions.id")),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.UniqueConstraint("task_id", "number"),
    )
    op.create_table(
        "evaluation_reviews",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("run_id", sa.String(), sa.ForeignKey("evaluation_runs.id"), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    for table, columns in (
        ("evaluation_assets", ("owner_id",)),
        ("evaluation_runs", ("owner_id", "status")),
        ("evaluation_tasks", ("run_id",)),
        ("evaluation_regressions", ("owner_id",)),
        ("evaluation_attempts", ("task_id", "regression_id")),
        ("evaluation_reviews", ("run_id",)),
    ):
        for column in columns:
            op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade():
    for table in ("evaluation_reviews", "evaluation_attempts", "evaluation_regressions",
                  "evaluation_tasks", "evaluation_runs", "evaluation_assets"):
        op.drop_table(table)
