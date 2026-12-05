"""Read-only employee work authorization status. No capture or grant changes."""
from datetime import timedelta
from sqlalchemy import select
from app.modules.agent_runtime.authorization import current_eligibility, as_utc, RUNTIME_TTL_SECONDS
from app.modules.agent_runtime.login_binding import belongs_to_login, belongs_to_assignment
from app.modules.agent_runtime.models import AgentRuntimeSession
from app.modules.devices.models import Device
from app.modules.employees.models import Employee


def fresh_heartbeat(seen, now):
    return seen is not None and now - timedelta(seconds=RUNTIME_TTL_SECONDS) <= as_utc(seen) <= now


def current_login_lease(rows, login_id, device_id):
    return any(belongs_to_login(key, login_id) and belongs_to_assignment(key, device_id) for key in rows)


async def read_work_status(context, *, login_id, now):
    session = context.tenant_session
    result = {"state": "no_employee_profile", "assigned_device": None,
              "device_online": False, "work_authorized": False, "work_control_eligible": False,
              "physical_device_verified": False, "native_enrollment_confirmed": False, "checked_at": now.isoformat()}
    employee_id = await session.scalar(select(Employee.id).where(
        Employee.user_id == context.actor_user_id, Employee.is_active.is_(True),
        Employee.employment_status == "active"))
    if employee_id is None:
        return result
    # UI visibility only. Keep authorization and enrollment proof unchanged.
    # A registered row is not physical-device or employee identity attestation.
    assigned_rows = (await session.execute(select(Device.device_uuid, Device.registered_at, Device.agent_identifier, Device.status).where(
        Device.employee_id == employee_id, Device.is_active.is_(True),
        Device.status.notin_(["disabled", "revoked"])).limit(2))).all()
    result["work_control_eligible"] = bool(len(assigned_rows) == 1 and
        assigned_rows[0].registered_at is not None and assigned_rows[0].agent_identifier and
        assigned_rows[0].status in ("active", "offline"))
    state, assigned, granted_at = await current_eligibility(session, employee_id=employee_id,
                                                         user_id=context.actor_user_id)
    result["state"] = state
    if state != "eligible":
        return result
    device = (await session.execute(select(Device.hostname, Device.status, Device.last_seen_at).where(
        Device.device_uuid == assigned, Device.employee_id == employee_id,
        Device.is_active.is_(True), Device.status.notin_(["disabled", "revoked"])))).one_or_none()
    if device is None:
        result["state"] = "no_assigned_device"
        return result
    result["assigned_device"] = device.hostname
    result["device_online"] = device.status == "active" and fresh_heartbeat(device.last_seen_at, now)
    cutoff = now - timedelta(seconds=RUNTIME_TTL_SECONDS)
    # Filter the login and device before limiting results. Never read other employees' leases.
    prefix = f"v4:{login_id.hex}:{assigned.hex}:" + "_" * 22
    keys = (await session.execute(select(AgentRuntimeSession.client_session_id).where(
        AgentRuntimeSession.user_id == context.actor_user_id,
        AgentRuntimeSession.employee_id == employee_id, AgentRuntimeSession.state == "active",
        AgentRuntimeSession.started_at >= granted_at, AgentRuntimeSession.started_at <= now,
        AgentRuntimeSession.started_at <= AgentRuntimeSession.last_heartbeat_at,
        AgentRuntimeSession.last_heartbeat_at >= cutoff, AgentRuntimeSession.last_heartbeat_at <= now,
        AgentRuntimeSession.client_session_id.like(prefix)).limit(20))).scalars().all()
    result["work_authorized"] = result["device_online"] and current_login_lease(keys, login_id, assigned)
    result["native_enrollment_confirmed"] = result["work_authorized"]
    result["state"] = ("device_offline" if not result["device_online"] else
                       "work_authorized" if result["work_authorized"] else "waiting_for_work_lease")
    return result
