"""Owner dashboard for explicitly approved native sessions.
No grants, automatic requests, capture, or media storage are created here.
The existing per-frame native authorization remains authoritative.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select

from app.core.exceptions import ValidationError
from app.modules.billing.workspace_billing import require_workspace_feature
from app.modules.desktop_agent.models import DesktopAgentDevice
from app.modules.employees.models import Employee
from app.modules.live_monitoring.access import can_access_employee
from app.modules.live_monitoring.live_screen_readiness import require_live_screen_ready
from app.modules.live_monitoring.models import LiveScreenSession
from app.modules.live_monitoring.native_authorization import explicit_native_approval, native_eligible

OPEN = ("requested", "accepted", "active")
MAX_PAGE_SIZE = 8


def visible_session_status(item, eligible, now):
    if item is None:
        return "not_sharing"
    if item.status in OPEN and item.expires_at <= now:
        return "expired"
    if item.status in ("accepted", "active") and not explicit_native_approval(item):
        return "approval_unverified"
    if item.status in OPEN and not eligible:
        return "authorization_unavailable"
    return item.status


async def require_dashboard_access(context, access):
    if not access.can_request_live_screen:
        raise HTTPException(403, "Live screen permission required.")
    await require_workspace_feature(context.control_session, access.workspace_id,
                                    access.actor_user_id, "live_screen")


def dashboard_query(access, search, limit, offset, device_id=None):
    """Only the authorized employee scope; desktop IDs are not installation UUIDs."""
    e, d = Employee, DesktopAgentDevice
    q = select(e.id, e.first_name, e.last_name, d).select_from(e).outerjoin(
        d, and_(d.employee_id == e.id, d.user_id == e.user_id)
    ).where(e.is_active.is_(True), e.employment_status == "active")
    if access.visible_employee_ids is not None:
        q = q.where(e.id.in_(tuple(access.visible_employee_ids)))
    if device_id is not None:
        q = q.where(d.id == device_id)
    term = search.strip().lower()
    if term:
        q = q.where(or_(func.lower(e.first_name).contains(term, autoescape=True),
                        func.lower(e.last_name).contains(term, autoescape=True),
                        func.lower(func.concat(e.first_name, " ", e.last_name)).contains(term, autoescape=True),
                        func.lower(d.device_name).contains(term, autoescape=True)))
    return q.order_by(e.last_name, e.first_name, e.id, d.id).offset(offset).limit(limit + 1)


async def request_ready(session, device, now):
    if device is None:
        return False
    try:
        require_live_screen_ready(device=device, now=now)
    except ValidationError:
        return False
    return await native_eligible(session, device, employee_id=device.employee_id)


async def read_dashboard(context, access, search, limit, offset, device_id=None):
    await require_dashboard_access(context, access)
    if not 1 <= limit <= MAX_PAGE_SIZE or offset < 0:
        raise HTTPException(422, "Invalid dashboard page.")
    session = context.tenant_session
    now = datetime.now(timezone.utc)
    rows = (await session.execute(dashboard_query(access, search, limit, offset, device_id))).all()
    items = []
    for employee_id, first_name, last_name, device in rows[:limit]:
        item = None
        eligible = await request_ready(session, device, now)
        if device is not None:
            # Prefer an unexpired open session owned by this exact viewer, otherwise
            # report their latest terminal state. No other requester's IDs or content.
            s = LiveScreenSession
            item = await session.scalar(select(s).where(
                s.employee_id == employee_id, s.device_id == device.id,
                s.requested_by_user_id == access.actor_user_id,
            ).order_by(case((and_(s.status.in_(OPEN), s.expires_at > now), 0), else_=1),
                       s.created_at.desc(), s.id.desc()).limit(1))
        status = visible_session_status(item, eligible, now)
        open_request = bool(item and item.status in OPEN and item.expires_at > now)
        items.append({
            "employee_id": str(employee_id),
            "employee_name": f"{first_name or ''} {last_name or ''}".strip(),
            "device_id": str(device.id) if device is not None else None,
            "device_name": device.device_name if device is not None else None,
            "device_status": ("disabled" if device.is_disabled else
                              "recent heartbeat" if device.last_seen_at >= now - timedelta(seconds=90)
                              else "offline or stale") if device is not None else "not enrolled",
            "last_seen_at": device.last_seen_at.isoformat() if device is not None else None,
            "request_ready": eligible and not open_request,
            "session_id": str(item.id) if item is not None else None,
            "session_status": status,
            "expires_at": item.expires_at.isoformat() if item is not None else None,
            "can_stop": open_request,
            "can_view": bool(status == "active" and eligible),
        })
    return {"items": items, "has_more": len(rows) > limit, "offset": offset}


def request_lock_key(device_id: UUID) -> int:
    return int.from_bytes(sha256(b"wfos-native-dashboard-request-v1:" + device_id.bytes).digest()[:8], "big", signed=True)


async def guard_manual_request(context, access, device_id):
    """Serialize explicit owner clicks per device; don't generate requests here."""
    await require_dashboard_access(context, access)
    session = context.tenant_session
    d = await session.get(DesktopAgentDevice, device_id)
    if d is None or not can_access_employee(access=access, employee_id=d.employee_id):
        raise HTTPException(403, "Device is not available in your employee scope.")
    # PostgreSQL transaction lock stays held until the request route commits.
    await session.execute(select(func.pg_advisory_xact_lock(request_lock_key(device_id))))
    now = datetime.now(timezone.utc)
    if not await request_ready(session, d, now):
        raise HTTPException(409, "Device or current employee work authorization is unavailable.")
    s = LiveScreenSession
    pending = await session.scalar(select(s.id).where(
        s.device_id == device_id, s.status.in_(OPEN), s.expires_at > now).limit(1))
    if pending is not None:
        raise HTTPException(409, "A screen request is already pending or active on this device.")
    recent = await session.scalar(select(s.id).where(
        s.device_id == device_id, s.created_at > now - timedelta(seconds=60)).limit(1))
    if recent is not None:
        raise HTTPException(429, "Please allow at least 60 seconds between requests to this device.")


async def stop_own_request(context, access, session_id):
    """Only end the request this viewer owns; no capture or consent change."""
    # Stopping must remain possible after a subscription changes.
    if not access.can_request_live_screen:
        raise HTTPException(403, "Live screen permission required.")
    session = context.tenant_session
    s = LiveScreenSession
    item = await session.scalar(select(s).where(
        s.id == session_id, s.requested_by_user_id == access.actor_user_id).with_for_update())
    if item is None or not can_access_employee(access=access, employee_id=item.employee_id):
        raise HTTPException(403, "Not authorized for this session.")
    if item.status in OPEN:
        item.status = "ended"
        item.ended_at = datetime.now(timezone.utc)
        item.end_reason = "requester_stop_sharing"
    final_status = item.status
    await session.commit()
    from app.modules.live_monitoring.native_http_gateway import revoke
    await revoke(str(access.workspace_id), str(session_id))
    return {"session_id": str(session_id), "status": final_status}
