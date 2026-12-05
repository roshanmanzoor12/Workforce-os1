"""Fail closed before a device observation is persisted. No capture functionality."""
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException
from sqlalchemy import select
from app.modules.devices.models import Device
from app.modules.agent_runtime.models import AgentRuntimeSession
from app.modules.agent_runtime.authorization import active_runtime_id, current_eligibility, as_utc
from app.modules.agent_runtime.login_binding import belongs_to_assignment
from app.modules.agent_runtime.work_proof import work_fresh


async def require_work_ingestion(session, authenticated_device, observed_at):
    now = datetime.now(timezone.utc)
    if (observed_at.tzinfo is None or observed_at.utcoffset() is None
            or observed_at > now + timedelta(seconds=5)
            or observed_at < now - timedelta(seconds=60)):
        raise HTTPException(403, "Observation outside confirmed work session.")
    device = await session.scalar(select(Device).where(
        Device.id == authenticated_device.device_id,
        Device.device_uuid == authenticated_device.device_uuid,
        Device.is_active.is_(True), Device.status == "active"))
    if device is None or device.employee_id is None:
        raise HTTPException(403, "Current work authorization required.")
    runtime_id = await active_runtime_id(session, employee_id=device.employee_id,
        device_uuid=authenticated_device.device_uuid, now=now)
    if runtime_id is None:
        raise HTTPException(403, "Current work authorization required.")
    # Hold the lease row until the existing persistence transaction commits.
    row = await session.scalar(select(AgentRuntimeSession).where(
        AgentRuntimeSession.id == runtime_id).with_for_update().execution_options(populate_existing=True))
    state, assigned, granted_at = await current_eligibility(session, employee_id=device.employee_id,
        user_id=row.user_id if row is not None else None)
    now = datetime.now(timezone.utc)
    if (row is None or row.state != "active" or row.employee_id != device.employee_id
            or state != "eligible" or assigned != authenticated_device.device_uuid
            or not belongs_to_assignment(row.client_session_id, assigned)
            or not work_fresh(row, now) or as_utc(row.started_at) < granted_at
            or observed_at < as_utc(row.started_at)
            or observed_at > now + timedelta(seconds=5)
            or observed_at < now - timedelta(seconds=60)):
        raise HTTPException(403, "Observation outside confirmed work session.")
