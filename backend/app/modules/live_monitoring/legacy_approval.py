"""Compatibility for legacy saved approval display/revocation only.
No grant, capture, owner impersonation, or auto-request capability.
"""
from datetime import datetime, timezone
from fastapi import HTTPException
from pydantic import BaseModel, StrictBool
from sqlalchemy import select, text, update
from app.modules.auth.models import RefreshSession
from app.modules.employees.models import Employee
from app.modules.desktop_agent.models import DesktopAgentDevice
from app.modules.live_monitoring.models import LiveScreenSession
from app.modules.live_monitoring.native_http_gateway import revoke as revoke_frames

class RevokeApprovalPayload(BaseModel):
    granted: StrictBool

async def verify_browser_session(context, session_id):
    current = await context.control_session.get(RefreshSession, session_id)
    if (current is None or current.user_id != context.actor_user_id
            or current.revoked_at is not None
            or current.expires_at <= datetime.now(timezone.utc)):
        raise HTTPException(401, "Current browser session required.")

async def own_employee(context):
    return await context.tenant_session.scalar(select(Employee.id).where(
        Employee.user_id == context.actor_user_id,
        Employee.is_active.is_(True),
        Employee.employment_status == "active"))

async def legacy_table_exists(session):
    return bool(await session.scalar(text("SELECT to_regclass('public.live_screen_saved_approvals')")))

async def read_legacy_approval(context, session_id):
    await verify_browser_session(context, session_id)
    employee = await own_employee(context)
    session = context.tenant_session
    if employee is None or not await legacy_table_exists(session):
        return {"granted": False, "automatic_approval_supported": False}
    granted = await session.scalar(text("""
        SELECT granted FROM public.live_screen_saved_approvals
        WHERE user_id=:user AND employee_id=:employee AND revoked_at IS NULL
    """), {"user": context.actor_user_id, "employee": employee})
    return {"granted": granted is True, "automatic_approval_supported": False}

async def revoke_legacy_approval(context, session_id, payload):
    if payload.granted is not False:
        raise HTTPException(409, "Saved automatic screen approval is disabled. Each session requires fresh approval.")
    await verify_browser_session(context, session_id)
    employee = await own_employee(context)
    if employee is None:
        raise HTTPException(403, "Active employee profile required.")
    session = context.tenant_session
    now = datetime.now(timezone.utc)
    if await legacy_table_exists(session):
        await session.execute(text("""
            UPDATE public.live_screen_saved_approvals SET granted=FALSE, revoked_at=:now
            WHERE user_id=:user AND employee_id=:employee AND granted IS TRUE
        """), {"now": now, "user": context.actor_user_id, "employee": employee})
    # The old preference was employee-scoped. End only that employee's sessions
    # on desktop devices still assigned to the authenticated user. No other user.
    devices = select(DesktopAgentDevice.id).where(
        DesktopAgentDevice.user_id == context.actor_user_id,
        DesktopAgentDevice.employee_id == employee)
    ended = (await session.execute(update(LiveScreenSession).where(
        LiveScreenSession.employee_id == employee,
        LiveScreenSession.device_id.in_(devices),
        LiveScreenSession.status.in_(("requested", "accepted", "active")),
    ).values(status="ended", ended_at=now, end_reason="employee_revoked_legacy_approval")
    .returning(LiveScreenSession.id))).scalars().all()
    await session.commit()
    for item in ended:
        await revoke_frames(str(context.workspace_id), str(item))
    return {"granted": False, "automatic_approval_supported": False, "ended_sessions": len(ended)}
