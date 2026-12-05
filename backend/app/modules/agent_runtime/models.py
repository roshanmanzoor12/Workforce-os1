from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


RUNTIME_STATE_ACTIVE = "active"
RUNTIME_STATE_ENDED = "ended"
RUNTIME_STATE_EXPIRED = "expired"


class AgentRuntimeSession(Base):
    __tablename__ = "agent_runtime_sessions"

    __table_args__ = (
        Index(
            "ix_agent_runtime_sessions_user_client_state",
            "user_id",
            "client_session_id",
            "state",
        ),
        Index(
            "ix_agent_runtime_sessions_employee_state_heartbeat",
            "employee_id",
            "state",
            "last_heartbeat_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
    )

    # Stable browser-tab identity. sessionStorage keeps this stable across
    # refresh while a new tab receives a new runtime lease.
    client_session_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    state: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=RUNTIME_STATE_ACTIVE,
        server_default=RUNTIME_STATE_ACTIVE,
    )

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    last_heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    end_reason: Mapped[str | None] = mapped_column(
        String(80),
        nullable=True,
    )
