"""Author feedback, original/output links and regeneration usage."""
from alembic import op
import sqlalchemy as sa

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "guidance_feedback_events",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("record_id", sa.String(64), nullable=False),
        sa.Column("guidance_id", sa.String(64), nullable=False),
        sa.Column("question_index", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("source_question", sa.JSON(), nullable=False),
        sa.Column("result_guidance_id", sa.String(64)),
        sa.Column("result_question", sa.JSON()),
        sa.Column("comparison", sa.String(20)),
        sa.Column("comparison_history", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("trace_id", sa.String(64)),
        sa.Column("metrics", sa.JSON()),
        sa.Column("error_code", sa.String(40)),
        sa.Column("client_elapsed_ms", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    for column in ["user_id", "record_id", "guidance_id", "result_guidance_id"]:
        op.create_index(f"ix_guidance_feedback_events_{column}", "guidance_feedback_events", [column])


def downgrade():
    op.drop_table("guidance_feedback_events")
