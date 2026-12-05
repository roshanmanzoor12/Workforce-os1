"""Add employee login runtime leases for assigned desktop agents."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "runtime_agent_01"
down_revision = "wfos_monitoring_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_runtime_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("client_session_id", sa.String(length=100), nullable=False),
        sa.Column(
            "state",
            sa.String(length=20),
            nullable=False,
            server_default="active",
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_reason", sa.String(length=80), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_agent_runtime_sessions"),
    )

    op.create_index(
        "ix_agent_runtime_sessions_user_client_state",
        "agent_runtime_sessions",
        ["user_id", "client_session_id", "state"],
        unique=False,
    )
    op.create_index(
        "ix_agent_runtime_sessions_employee_state_heartbeat",
        "agent_runtime_sessions",
        ["employee_id", "state", "last_heartbeat_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_agent_runtime_sessions_employee_state_heartbeat",
        table_name="agent_runtime_sessions",
    )
    op.drop_index(
        "ix_agent_runtime_sessions_user_client_state",
        table_name="agent_runtime_sessions",
    )
    op.drop_table("agent_runtime_sessions")
