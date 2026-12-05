"""Current tenant-local eligibility for native screen delivery. No capture or grants."""
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from app.modules.devices.models import Device
from app.modules.employees.models import Employee
from app.modules.monitoring.models import MonitoringConsent
from app.modules.agent_runtime.authorization import active_runtime_id

async def native_eligible(session, desktop, *, device_uuid=None, employee_id=None):
    if desktop is None or desktop.is_disabled or desktop.employee_id is None:
        return False
    if device_uuid is not None and desktop.installation_id != device_uuid:
        return False
    if employee_id is not None and desktop.employee_id != employee_id:
        return False
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=90)
    device = await session.scalar(select(Device.id).where(
        Device.device_uuid == desktop.installation_id, Device.employee_id == desktop.employee_id,
        Device.is_active.is_(True), Device.status == 'active', Device.last_seen_at >= cutoff))
    if device is None:
        return False
    employee = await session.scalar(select(Employee.id).where(
        Employee.id == desktop.employee_id, Employee.user_id == desktop.user_id,
        Employee.is_active.is_(True), Employee.employment_status == 'active'))
    if employee is None:
        return False
    consent = await session.scalar(select(MonitoringConsent.id).where(
        MonitoringConsent.user_id == desktop.user_id, MonitoringConsent.granted.is_(True),
        MonitoringConsent.revoked_at.is_(None)))
    if consent is None:
        return False
    return await active_runtime_id(
        session, employee_id=desktop.employee_id, device_uuid=desktop.installation_id,
        user_id=desktop.user_id, now=datetime.now(timezone.utc),
    ) is not None

def explicit_native_approval(item):
    return item is not None and bool((item.metadata_json or {}).get('native_explicit_approval_r7') is True)
