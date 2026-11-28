"""Add append-only agent execution observability events."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "7c2e9a4b1d60"
down_revision = "4b7d2e9a1c63"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_execution_events",
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("execution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("agent_name", sa.String(length=40), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=True),
        sa.Column("message", sa.String(length=500), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["execution_id"], ["agent_executions.execution_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_agent_execution_events_org_execution_time", "agent_execution_events",
        ["organization_id", "execution_id", "occurred_at"],
    )
    op.create_index(
        "ix_agent_execution_events_type", "agent_execution_events", ["event_type"]
    )


def downgrade():
    op.drop_index("ix_agent_execution_events_type", table_name="agent_execution_events")
    op.drop_index("ix_agent_execution_events_org_execution_time", table_name="agent_execution_events")
    op.drop_table("agent_execution_events")
