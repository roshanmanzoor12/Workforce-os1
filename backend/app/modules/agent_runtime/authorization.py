"""Restrictive compatibility gate for existing employee-scoped runtime leases.

A unique assignment is NOT proof of the browser's physical computer. This module
never creates enrollment, grants consent, or approves screen sharing. Ambiguous
assignments fail closed until a device-bound work session is implemented.
"""
from datetime import datetime, timedelta, timezone
from sqlalchemy import select, update
from app.modules.agent_runtime.models import AgentRuntimeSession
from app.modules.agent_runtime.login_binding import assignment_pattern, belongs_to_assignment
from app.modules.agent_runtime.work_proof import PENDING, CONFIRMED
from app.modules.devices.models import Device
from app.modules.employees.models import Employee
from app.modules.monitoring.models import MonitoringConsent, MonitoringLiveSession
from app.modules.desktop_agent.models import DesktopAgentDevice
from app.modules.live_monitoring.models import LiveScreenSession

RUNTIME_TTL_SECONDS = 90


def as_utc(value):
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def current_eligibility(session, *, employee_id, user_id=None):
    """Returns (state, device UUID, current consent timestamp). No writes."""
    e, c, d = Employee.__table__, MonitoringConsent.__table__, Device.__table__
    statement = select(e.c.user_id).where(
        e.c.id == employee_id, e.c.is_active.is_(True),
        e.c.employment_status == 'active', e.c.user_id.is_not(None),
    )
    if user_id is not None:
        statement = statement.where(e.c.user_id == user_id)
    owner = await session.scalar(statement)
    if owner is None:
        return 'employee_inactive', None, None
    granted_at = await session.scalar(select(c.c.granted_at).where(
        c.c.user_id == owner, c.c.granted.is_(True), c.c.revoked_at.is_(None),
    ))
    if granted_at is None:
        return 'consent_required', None, None
    rows = (await session.execute(select(d.c.device_uuid).where(
        d.c.employee_id == employee_id, d.c.is_active.is_(True),
        d.c.status.notin_(['disabled', 'revoked']),
    ).limit(2))).scalars().all()
    if len(rows) != 1:
        return ('device_assignment_ambiguous' if rows else 'no_assigned_device'), None, None
    return 'eligible', rows[0], as_utc(granted_at)


async def active_runtime_id(session, *, employee_id, device_uuid, now, user_id=None):
    if employee_id is None or device_uuid is None:
        return None
    state, assigned, granted_at = await current_eligibility(
        session, employee_id=employee_id, user_id=user_id,
    )
    if state != 'eligible' or assigned != device_uuid:
        return None
    r, e = AgentRuntimeSession.__table__, Employee.__table__
    rows = (await session.execute(select(r.c.id, r.c.client_session_id).join(e, e.c.id == r.c.employee_id).where(
        r.c.employee_id == employee_id, r.c.user_id == e.c.user_id,
        r.c.state == 'active', r.c.started_at >= granted_at,
        r.c.started_at <= r.c.last_heartbeat_at, r.c.started_at <= now,
        r.c.client_session_id.like(assignment_pattern(device_uuid)),
        r.c.last_heartbeat_at >= now - timedelta(seconds=RUNTIME_TTL_SECONDS),
        r.c.last_heartbeat_at <= now,
    ).order_by(r.c.last_heartbeat_at.desc()).limit(20))).all()
    for runtime_id, key in rows:
        if belongs_to_assignment(key, device_uuid):
            return runtime_id
    return None


async def end_user_monitoring(session, *, user_id, now, reason="consent_revoked"):
    """End existing leases and pending/accepted/active screen sessions.

    Caller commits with the consent update. Existing history is retained.
    Return IDs for post-commit invalidation of in-process temporary frames.
    """
    if reason not in {"consent_revoked", "employee_logout"}:
        raise ValueError("Unknown monitoring termination reason")
    r, e = AgentRuntimeSession.__table__, Employee.__table__
    d, old, live = (DesktopAgentDevice.__table__, MonitoringLiveSession.__table__,
                    LiveScreenSession.__table__)
    await session.execute(update(r).where(r.c.user_id == user_id, r.c.state.in_(['active', PENDING, CONFIRMED])).values(
        state='ended', ended_at=now, end_reason=reason))
    devices = select(d.c.id).where(d.c.user_id == user_id)
    employees = select(e.c.id).where(e.c.user_id == user_id)
    await session.execute(update(old).where(old.c.device_id.in_(devices),
        old.c.status.in_(['requested', 'accepted', 'active'])).values(
        status='ended', ended_at=now, end_reason=reason))
    result = await session.execute(update(live).where(
        live.c.employee_id.in_(employees), live.c.status.in_(['requested', 'accepted', 'active']),
    ).values(status='ended', ended_at=now, end_reason=reason).returning(live.c.id))
    return list(result.scalars().all())
