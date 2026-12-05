from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.db.tenant import tenant_session
from app.modules.agent_runtime.authorization import active_runtime_id
from app.modules.desktop_agent.models import DesktopAgentDevice
from app.modules.devices.auth_dependency import get_authenticated_device
from app.modules.devices.auth_service import AuthenticatedDeviceContext


RUNTIME_OFFLINE_AFTER_SECONDS = 90


class DeviceRuntimeStateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    active: bool
    state: str
    session_id: uuid.UUID | None = None
    employee_id: uuid.UUID | None = None
    checked_at: datetime
    offline_after_seconds: int


router = APIRouter(
    prefix="/device-agent",
    tags=["Device Agent"],
)


@router.get(
    "/runtime-state",
    response_model=DeviceRuntimeStateResponse,
)
async def get_runtime_state(
    authenticated_device: AuthenticatedDeviceContext = Depends(
        get_authenticated_device
    ),
) -> DeviceRuntimeStateResponse:
    """Return the server-authoritative employee runtime lease for this device."""
    now = datetime.now(timezone.utc)

    async with tenant_session(
        authenticated_device.database_name,
        cluster_key=authenticated_device.cluster_key,
    ) as session:
        desktop = await session.scalar(
            select(DesktopAgentDevice).where(
                DesktopAgentDevice.installation_id
                == authenticated_device.device_uuid,
                DesktopAgentDevice.is_disabled.is_(False),
            )
        )

        if desktop is None or desktop.employee_id is None:
            return DeviceRuntimeStateResponse(
                active=False,
                state="inactive",
                checked_at=now,
                offline_after_seconds=RUNTIME_OFFLINE_AFTER_SECONDS,
            )

        runtime_id = await active_runtime_id(
            session, employee_id=desktop.employee_id,
            device_uuid=authenticated_device.device_uuid, now=now,
            user_id=desktop.user_id,
        )

        return DeviceRuntimeStateResponse(
            active=runtime_id is not None,
            state="active" if runtime_id is not None else "inactive",
            session_id=runtime_id,
            employee_id=desktop.employee_id,
            checked_at=now,
            offline_after_seconds=RUNTIME_OFFLINE_AFTER_SECONDS,
        )
