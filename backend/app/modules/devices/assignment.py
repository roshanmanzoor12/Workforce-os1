from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.desktop_agent.models import DesktopAgentDevice
from app.modules.devices.models import Device


async def resolve_and_sync_device_employee(
    session: AsyncSession,
    *,
    device: Device,
    device_uuid: uuid.UUID,
) -> uuid.UUID | None:
    # Device.employee_id is the authoritative workspace assignment.
    # Never overwrite an explicit unassignment from an old desktop-agent row.
    await synchronize_desktop_assignment(
        session,
        device_uuid=device_uuid,
        employee_id=device.employee_id,
    )
    return device.employee_id


async def synchronize_desktop_assignment(
    session: AsyncSession,
    *,
    device_uuid: uuid.UUID,
    employee_id: uuid.UUID | None,
) -> None:
    """Keep the legacy desktop-agent mapping aligned, including unassignment.

    This does not create new desktop-agent registrations or authorize monitoring.
    """
    desktop = await session.scalar(
        select(DesktopAgentDevice).where(
            DesktopAgentDevice.installation_id == device_uuid,
            DesktopAgentDevice.is_disabled.is_(False),
        )
    )
    if desktop is not None and desktop.employee_id != employee_id:
        desktop.employee_id = employee_id
        await session.flush()
