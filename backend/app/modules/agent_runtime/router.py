from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select, update

from app.modules.desktop_agent.models import DesktopAgentDevice
from app.db.tenant_dependency import TenantScope
from app.modules.auth.models import RefreshSession
from app.modules.employees.models import Employee
from app.modules.devices.models import Device
from .work_proof import PENDING, CONFIRMED, CHALLENGE_SECONDS, startable, work_fresh
from .renewal import verify_receipt, signing_secret
from app.modules.tenant_api.dependencies import get_authorized_tenant_context

from .authorization import as_utc, current_eligibility, end_user_monitoring
from .login_binding import verified_login_root, lease_key, belongs_to_login, belongs_to_assignment
from app.modules.live_monitoring.native_http_gateway import revoke as revoke_native_frames
from .models import (
    AgentRuntimeSession,
    RUNTIME_STATE_ACTIVE,
    RUNTIME_STATE_ENDED,
    RUNTIME_STATE_EXPIRED,
)
from .schemas import (
    AgentRuntimeHeartbeatRequest,
    AgentRuntimeHeartbeatResponse,
    AgentRuntimeStartRequest,
    AgentRuntimeVerifiedStartRequest,
    AgentRuntimeStartResponse,
    AgentRuntimeStopRequest,
    AgentRuntimeStopResponse,
)


router = APIRouter(
    prefix="/workspaces/{workspace_id}/agent-runtime",
    tags=["Agent Runtime"],
)

Context = Annotated[Any, Depends(get_authorized_tenant_context)]
HEARTBEAT_SECONDS = 15
OFFLINE_AFTER_SECONDS = 90


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_client_session_id(value: str) -> str:
    value = value.strip()
    if not value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="client_session_id is required.",
        )
    return value[:100]


async def current_employee(context: Any) -> Employee | None:
    return await context.tenant_session.scalar(
        select(Employee).where(
            Employee.user_id == context.actor_user_id,
            Employee.is_active.is_(True),
            Employee.employment_status == "active",
        )
    )


async def assigned_device_ids(context: Any, employee_id: uuid.UUID, assigned: uuid.UUID) -> list[uuid.UUID]:
    result = await context.tenant_session.execute(
        select(DesktopAgentDevice.id)
        .where(
            DesktopAgentDevice.employee_id == employee_id,
            DesktopAgentDevice.user_id == context.actor_user_id,
            DesktopAgentDevice.installation_id == assigned,
            DesktopAgentDevice.is_disabled.is_(False),
        )
        .order_by(DesktopAgentDevice.created_at.asc())
    )
    return list(result.scalars().all())


async def expire_stale_sessions(context: Any, employee_id: uuid.UUID, now: datetime) -> None:
    cutoff = now - timedelta(seconds=OFFLINE_AFTER_SECONDS)
    await context.tenant_session.execute(
        update(AgentRuntimeSession)
        .where(
            AgentRuntimeSession.employee_id == employee_id,
            AgentRuntimeSession.state == RUNTIME_STATE_ACTIVE,
            AgentRuntimeSession.last_heartbeat_at < cutoff,
        )
        .values(
            state=RUNTIME_STATE_EXPIRED,
            ended_at=now,
            end_reason="heartbeat_timeout",
        )
    )


async def fresh_assigned_device(context, employee_id, assigned, now):
    return await context.tenant_session.scalar(select(Device.id).where(
        Device.device_uuid == assigned, Device.employee_id == employee_id,
        Device.is_active.is_(True), Device.status == "active",
        Device.last_seen_at >= now - timedelta(seconds=90), Device.last_seen_at <= now,
    )) is not None


async def lock_employee_and_require_idle(context, employee_id, now):
    await context.tenant_session.execute(select(Employee.id).where(Employee.id == employee_id).with_for_update())
    await expire_stale_sessions(context, employee_id, now)
    active = await context.tenant_session.scalar(select(AgentRuntimeSession.id).where(
        AgentRuntimeSession.employee_id == employee_id, AgentRuntimeSession.state == RUNTIME_STATE_ACTIVE,
        AgentRuntimeSession.client_session_id.like("v4:%"),
        AgentRuntimeSession.last_heartbeat_at >= now - timedelta(seconds=OFFLINE_AFTER_SECONDS),
    ).limit(1))
    if active is not None:
        raise HTTPException(409, "A work session is already active. End it before starting another.")


@router.post("/challenge")
async def create_work_challenge(workspace_id: uuid.UUID, payload: AgentRuntimeStartRequest,
                                request: Request, context: Context):
    login_id = await verified_login_root(request, context)
    employee = await current_employee(context)
    if employee is None:
        raise HTTPException(403, "Active employee required.")
    state, assigned, granted_at = await current_eligibility(
        context.tenant_session, employee_id=employee.id, user_id=context.actor_user_id)
    now = utc_now()
    if state != "eligible" or not await fresh_assigned_device(context, employee.id, assigned, now):
        raise HTTPException(409, "Assigned computer must be online and monitoring permission granted.")
    # Serialize challenge creation with other challenge requests for this employee.
    await lock_employee_and_require_idle(context, employee.id, now)
    key = lease_key(login_id, assigned, normalize_client_session_id(payload.client_session_id))
    # Supersede unfinished challenges for this actor; never approve or revive one.
    await context.tenant_session.execute(update(AgentRuntimeSession).where(
        AgentRuntimeSession.user_id == context.actor_user_id,
        AgentRuntimeSession.employee_id == employee.id,
        AgentRuntimeSession.state.in_([PENDING, CONFIRMED]),
    ).values(state=RUNTIME_STATE_ENDED, ended_at=now, end_reason="challenge_superseded"))
    challenge = AgentRuntimeSession(id=uuid.uuid4(), user_id=context.actor_user_id,
        employee_id=employee.id, client_session_id=key, state=PENDING,
        started_at=now, last_heartbeat_at=now)
    context.tenant_session.add(challenge)
    await context.tenant_session.commit()
    return {"challenge_id": challenge.id, "expires_in": CHALLENGE_SECONDS}


@router.post("/start", response_model=AgentRuntimeStartResponse, status_code=status.HTTP_200_OK)
async def start_agent_runtime(workspace_id: uuid.UUID, payload: AgentRuntimeVerifiedStartRequest,
                              request: Request, context: Context) -> AgentRuntimeStartResponse:
    login_id = await verified_login_root(request, context)
    employee = await current_employee(context)
    if employee is None:
        raise HTTPException(403, "Active employee required.")
    state, assigned, granted_at = await current_eligibility(
        context.tenant_session, employee_id=employee.id, user_id=context.actor_user_id)
    now = utc_now()
    if state != "eligible" or not await fresh_assigned_device(context, employee.id, assigned, now):
        raise HTTPException(409, "Work authorization is not eligible.")
    await lock_employee_and_require_idle(context, employee.id, now)
    row = await context.tenant_session.scalar(select(AgentRuntimeSession).where(
        AgentRuntimeSession.id == payload.challenge_id,
        AgentRuntimeSession.user_id == context.actor_user_id,
    ).with_for_update())
    if not startable(row, login_id=login_id, device_id=assigned, employee_id=employee.id,
        user_id=context.actor_user_id, client_id=normalize_client_session_id(payload.client_session_id),
        granted_at=granted_at, now=now):
        raise HTTPException(409, "Fresh native confirmation required.")
    row.state = RUNTIME_STATE_ACTIVE
    row.started_at = now
    row.last_heartbeat_at = now
    # Never reuse a pending/confirmed row after activation, even on HTTP retry.
    session_id = row.id
    await context.tenant_session.commit()
    return AgentRuntimeStartResponse(session_id=session_id, state=RUNTIME_STATE_ACTIVE,
        active=True, device_ids=await assigned_device_ids(context, employee.id, assigned),
        heartbeat_seconds=HEARTBEAT_SECONDS, offline_after_seconds=OFFLINE_AFTER_SECONDS)


@router.post(
    "/heartbeat",
    response_model=AgentRuntimeHeartbeatResponse,
    status_code=status.HTTP_200_OK,
)
async def heartbeat_agent_runtime(
    workspace_id: uuid.UUID,
    payload: AgentRuntimeHeartbeatRequest,
    request: Request,
    context: Context,
) -> AgentRuntimeHeartbeatResponse:
    login_id = await verified_login_root(request, context)
    now = utc_now()
    session = await context.tenant_session.scalar(
        select(AgentRuntimeSession)
        .where(
            AgentRuntimeSession.id == payload.session_id,
            AgentRuntimeSession.user_id == context.actor_user_id,
            AgentRuntimeSession.state == RUNTIME_STATE_ACTIVE,
        )
        .with_for_update()
    )

    if session is None or not belongs_to_login(session.client_session_id, login_id):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Agent runtime session is no longer active.",
        )

    eligibility, assigned, granted_at = await current_eligibility(
        context.tenant_session, employee_id=session.employee_id, user_id=context.actor_user_id,
    )
    if (eligibility != "eligible" or not belongs_to_assignment(session.client_session_id, assigned)
            or as_utc(session.started_at) < granted_at):
        session.state = RUNTIME_STATE_ENDED
        session.ended_at = now
        session.end_reason = (eligibility if eligibility != "eligible" else
                              "assignment_changed" if not belongs_to_assignment(session.client_session_id, assigned)
                              else "consent_changed")
        await context.tenant_session.commit()
        raise HTTPException(status_code=410, detail="Work authorization no longer valid.")

    if not work_fresh(session, now) or not await fresh_assigned_device(context, session.employee_id, assigned, now):
        session.state = RUNTIME_STATE_EXPIRED
        session.ended_at = now
        session.end_reason = "work_heartbeat_expired"
        await context.tenant_session.commit()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Agent runtime session expired.",
        )

    # A browser heartbeat alone is never sufficient. Recheck the same tab,
    # then consume a receipt bound to the current database row version.
    if (session.client_session_id != lease_key(login_id, assigned, normalize_client_session_id(payload.client_session_id))
            or not verify_receipt(payload.native_receipt, session, workspace_id, assigned, now, signing_secret())
            or now <= as_utc(session.last_heartbeat_at)):
        raise HTTPException(403, "Fresh local work-session proof required.")
    session.last_heartbeat_at = now
    await context.tenant_session.commit()

    return AgentRuntimeHeartbeatResponse(
        session_id=session.id,
        state=RUNTIME_STATE_ACTIVE,
        active=True,
        heartbeat_seconds=HEARTBEAT_SECONDS,
        offline_after_seconds=OFFLINE_AFTER_SECONDS,
    )


@router.post(
    "/stop",
    response_model=AgentRuntimeStopResponse,
    status_code=status.HTTP_200_OK,
)
async def stop_agent_runtime(
    workspace_id: uuid.UUID,
    payload: AgentRuntimeStopRequest,
    request: Request,
    context: Context,
) -> AgentRuntimeStopResponse:
    session = await context.tenant_session.scalar(
        select(AgentRuntimeSession)
        .where(
            AgentRuntimeSession.id == payload.session_id,
            AgentRuntimeSession.user_id == context.actor_user_id,
        )
        .with_for_update()
    )

    login_id = await verified_login_root(request, context)
    if session is None or not belongs_to_login(session.client_session_id, login_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent runtime session not found.",
        )

    now = utc_now()
    if session.state in (RUNTIME_STATE_ACTIVE, PENDING, CONFIRMED):
        session.state = RUNTIME_STATE_ENDED
        session.ended_at = now
        session.end_reason = "employee_logout_or_workspace_closed"

    await context.tenant_session.commit()

    return AgentRuntimeStopResponse(
        session_id=session.id,
        ended=True,
    )


@router.post("/stop-workspace")
async def stop_workspace_runtime(workspace_id: uuid.UUID, context: Context):
    """Explicit logout: stop the actor's sessions in this tenant, not consent.

    Membership and physical tenant identity are enforced by Context.
    No caller-provided employee, device or session IDs are accepted.
    """
    if context.workspace_id != workspace_id:
        raise HTTPException(status_code=403, detail="Workspace mismatch.")
    ended = await end_user_monitoring(
        context.tenant_session, user_id=context.actor_user_id,
        now=utc_now(), reason="employee_logout",
    )
    await context.tenant_session.commit()
    for session_id in ended:
        await revoke_native_frames(str(workspace_id), str(session_id))
    return {"ended": True, "ended_screen_sessions": len(ended)}


@router.get("/my-status")
async def my_runtime_status(workspace_id: uuid.UUID, request: Request, context: Context):
    """Actor-only status; a lease or heartbeat is not proof of capture or local presence."""
    from .work_status import read_work_status
    login_id = await verified_login_root(request, context)
    from .attendance_review import own_login_stamp
    now = utc_now()
    result = await read_work_status(context, login_id=login_id, now=now)
    # Only show the authenticated employee their own login age. No new tracking record.
    result["signed_in_at"] = None
    if result.get("work_control_eligible"):
        stamp = await context.control_session.scalar(select(RefreshSession.created_at).where(
            RefreshSession.id == login_id, RefreshSession.user_id == context.actor_user_id))
        result["signed_in_at"] = own_login_stamp(stamp, now)
    return result


@router.get("/owner-attendance-review")
async def owner_attendance_review(scope: TenantScope, day: date,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0):
    from .attendance_review import read_owner_review
    return await read_owner_review(scope, day=day, now=utc_now(), limit=limit, offset=offset)

