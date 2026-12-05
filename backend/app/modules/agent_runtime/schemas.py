from __future__ import annotations

import uuid
from pydantic import BaseModel, ConfigDict, Field


class AgentRuntimeSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentRuntimeStartRequest(AgentRuntimeSchema):
    client_session_id: str = Field(min_length=16, max_length=100)


class AgentRuntimeVerifiedStartRequest(AgentRuntimeStartRequest):
    challenge_id: uuid.UUID


class AgentRuntimeHeartbeatRequest(AgentRuntimeSchema):
    session_id: uuid.UUID
    client_session_id: str = Field(min_length=16, max_length=100)
    native_receipt: str = Field(min_length=66, max_length=100)


class AgentRuntimeStopRequest(AgentRuntimeSchema):
    session_id: uuid.UUID


class AgentRuntimeStartResponse(AgentRuntimeSchema):
    session_id: uuid.UUID | None = None
    state: str
    active: bool
    device_ids: list[uuid.UUID] = Field(default_factory=list)
    heartbeat_seconds: int
    offline_after_seconds: int


class AgentRuntimeHeartbeatResponse(AgentRuntimeSchema):
    session_id: uuid.UUID
    state: str
    active: bool
    heartbeat_seconds: int
    offline_after_seconds: int


class AgentRuntimeStopResponse(AgentRuntimeSchema):
    session_id: uuid.UUID
    ended: bool
