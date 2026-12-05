from __future__ import annotations

import uuid
import logging
import re
from sqlalchemy.exc import SQLAlchemyError
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from sqlalchemy import select
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app.modules.attendance.enums import AttendanceEventType, AttendanceSource
from app.modules.employees.models import Employee
from app.modules.attendance.models import AttendanceRecord
from app.modules.workspace_permissions.service import WorkspacePermissionService
from app.modules.workspaces.models import Workspace

from fastapi import (
    APIRouter,
    Query,
    status,
)

from app.core.exceptions import (
    ValidationError,
)
from app.db.tenant_dependency import (
    TenantScope,
)
from app.modules.attendance.enums import (
    AttendanceStatus,
)
from app.modules.attendance.schemas import (
    AttendanceDayDetailResponse,
    AttendanceDayResponse,
    AttendanceDayUpdateRequest,
    AttendanceEventCreateRequest,
    AttendanceEventResponse,
    AttendanceListResponse,
    AttendanceSummaryResponse,
)
from app.modules.attendance.service import (
    AttendanceService,
)


# =========================================================
# ROUTER
# =========================================================


router = APIRouter(
    prefix=(
        "/workspaces/{workspace_id}/attendance"
    ),
    tags=["Attendance"],
)


# =========================================================
# RBAC
# =========================================================


ATTENDANCE_WRITE_ROLES = frozenset(
    {
        "owner",
        "admin",
    }
)


def get_scope_role(
    scope: TenantScope,
) -> str | None:
    """
    Resolve the trusted workspace role from TenantScope.

    Role information must never come from client input.
    """

    role_key = getattr(
        scope,
        "role_key",
        None,
    )

    if isinstance(
        role_key,
        str,
    ):
        return role_key

    context = getattr(
        scope,
        "context",
        None,
    )

    if context is None:
        return None

    role_key = getattr(
        context,
        "role_key",
        None,
    )

    if isinstance(
        role_key,
        str,
    ):
        return role_key

    return None


def get_scope_actor_user_id(scope: TenantScope) -> uuid.UUID:
    actor = getattr(scope, "user_id", None)
    if not isinstance(actor, uuid.UUID):
        raise HTTPException(403, "Authenticated workspace actor required.")
    return actor


def can_read_all(scope):
    return get_scope_role(scope) in ATTENDANCE_WRITE_ROLES and WorkspacePermissionService(scope).has("attendance.all.read")


async def self_employee_id(scope):
    actor = get_scope_actor_user_id(scope)
    employee_id = await scope.session.scalar(select(Employee.id).where(Employee.user_id == actor))
    if employee_id is None:
        raise HTTPException(403, "Linked employee record required.")
    return employee_id


async def read_employee_id(scope, employee_id=None):
    if can_read_all(scope):
        return employee_id
    WorkspacePermissionService(scope).require("attendance.self.read")
    own = await self_employee_id(scope)
    if employee_id is not None and employee_id != own:
        raise HTTPException(403, "Only your attendance may be read.")
    return own


async def workspace_zone(scope):
    if scope.control_session is None:
        raise HTTPException(503, "Workspace timezone unavailable.")
    value = await scope.control_session.scalar(select(Workspace.timezone).where(Workspace.id == scope.workspace_id))
    try:
        return ZoneInfo(value)
    except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
        raise HTTPException(409, "Workspace timezone needs configuration.") from exc


class SelfAttendanceEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_type: AttendanceEventType
    expected_revision: str = Field(pattern=r"^[0-9a-f]{64}$")


def require_attendance_write_access(
    scope: TenantScope,
) -> None:
    """
    Administrative attendance record correction requires
    workspace OWNER or ADMIN.

    Normal attendance event recording remains available through
    the authorized tenant scope.
    """

    if not can_read_all(scope):
        raise HTTPException(403, "Owner or admin attendance access required.")
    WorkspacePermissionService(scope).require("attendance.manage")


# =========================================================
# SERVICE FACTORY
# =========================================================


def get_attendance_service(
    scope: TenantScope,
) -> AttendanceService:
    """
    Build AttendanceService from the already-authorized
    tenant AsyncSession.
    """

    return AttendanceService(
        scope.session
    )


# =========================================================
# ATTENDANCE EVENTS
# =========================================================


@router.post(
    "/employees/{employee_id}/events",
    response_model=AttendanceEventResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record attendance event",
)
async def record_attendance_event(
    employee_id: uuid.UUID,
    payload: AttendanceEventCreateRequest,
    scope: TenantScope,
) -> AttendanceEventResponse:
    WorkspacePermissionService(scope).require("attendance.self.read")
    if employee_id != await self_employee_id(scope):
        raise HTTPException(403, "Only your own attendance may be recorded.")
    service = get_attendance_service(scope)
    return await service.record_event(
        employee_id=employee_id,
        actor_user_id=(
            get_scope_actor_user_id(
                scope
            )
        ),
        request=payload,
        zone=await workspace_zone(scope),
    )


def _attendance_read_error(stage: str, exc: SQLAlchemyError) -> HTTPException:
    original = getattr(exc, "orig", None)
    code = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    safe_code = code if isinstance(code, str) and re.fullmatch(r"[A-Z0-9]{5}", code) else "unknown"
    safe_stage = stage if stage in {"workspace_timezone", "tenant_attendance"} else "unknown"
    logging.getLogger(__name__).warning("attendance_read_failed stage=%s sqlstate=%s", safe_stage, safe_code)
    return HTTPException(503, f"Attendance read failed ({safe_stage}, SQLSTATE {safe_code}). Ask your administrator to review the database schema or connection.")


@router.get("/self/status")
async def self_attendance_status(scope: TenantScope):
    WorkspacePermissionService(scope).require("attendance.self.read")
    # The control-session dependency otherwise labels tenant SQL errors as
    # control database failures. Record only stage and validated SQLSTATE.
    actor = get_scope_actor_user_id(scope)
    try:
        zone = await workspace_zone(scope)
    except SQLAlchemyError as exc:
        raise _attendance_read_error("workspace_timezone", exc) from None
    try:
        return await get_attendance_service(scope).self_status(actor, zone)
    except SQLAlchemyError as exc:
        raise _attendance_read_error("tenant_attendance", exc) from None


@router.post("/self/events", response_model=AttendanceEventResponse, status_code=201)
async def self_attendance_event(payload: SelfAttendanceEvent, scope: TenantScope):
    WorkspacePermissionService(scope).require("attendance.self.read")
    zone = await workspace_zone(scope)
    return await get_attendance_service(scope).record_event(employee_id=await self_employee_id(scope),
        actor_user_id=get_scope_actor_user_id(scope), zone=zone,
        expected_revision=payload.expected_revision,
        request=AttendanceEventCreateRequest(event_type=payload.event_type,
            occurred_at=datetime.now(timezone.utc), source=AttendanceSource.WEB))


# =========================================================
# ATTENDANCE RECORDS
# =========================================================


@router.get(
    "/records",
    response_model=AttendanceListResponse,
    status_code=status.HTTP_200_OK,
    summary="List attendance records",
)
async def list_attendance_records(
    scope: TenantScope,
    employee_id: (
        uuid.UUID | None
    ) = Query(
        default=None,
    ),
    start_date: (
        date | None
    ) = Query(
        default=None,
    ),
    end_date: (
        date | None
    ) = Query(
        default=None,
    ),
    attendance_status: (
        AttendanceStatus | None
    ) = Query(
        default=None,
        alias="status",
    ),
) -> AttendanceListResponse:
    service = get_attendance_service(
        scope
    )

    return await service.list_days(
        employee_id=await read_employee_id(scope, employee_id),
        start_date=start_date,
        end_date=end_date,
        status=attendance_status,
    )


@router.get(
    "/records/{attendance_record_id}",
    response_model=(
        AttendanceDayDetailResponse
    ),
    status_code=status.HTTP_200_OK,
    summary="Get attendance record",
)
async def get_attendance_record(
    attendance_record_id: uuid.UUID,
    scope: TenantScope,
) -> AttendanceDayDetailResponse:
    service = get_attendance_service(
        scope
    )

    if not can_read_all(scope):
        own = await read_employee_id(scope)
        record_id = await scope.session.scalar(select(AttendanceRecord.id).where(
            AttendanceRecord.id == attendance_record_id, AttendanceRecord.employee_id == own))
        if record_id is None:
            raise HTTPException(404, "Attendance record not found.")
    return await service.get_day(
        attendance_day_id=(
            attendance_record_id
        ),
    )


@router.patch(
    "/records/{attendance_record_id}",
    response_model=AttendanceDayResponse,
    status_code=status.HTTP_200_OK,
    summary="Update attendance record",
)
async def update_attendance_record(
    attendance_record_id: uuid.UUID,
    payload: AttendanceDayUpdateRequest,
    scope: TenantScope,
) -> AttendanceDayResponse:
    require_attendance_write_access(
        scope
    )

    service = get_attendance_service(
        scope
    )

    return await service.update_day(
        payload,
        actor_user_id=get_scope_actor_user_id(scope),
        attendance_day_id=(
            attendance_record_id
        ),
    )


# =========================================================
# ATTENDANCE SUMMARY
# =========================================================


@router.get(
    "/employees/{employee_id}/summary",
    response_model=AttendanceSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get employee attendance summary",
)
async def get_employee_attendance_summary(
    employee_id: uuid.UUID,
    scope: TenantScope,
    start_date: date = Query(
        ...,
    ),
    end_date: date = Query(
        ...,
    ),
) -> AttendanceSummaryResponse:
    service = get_attendance_service(
        scope
    )

    return await service.employee_summary(
        employee_id=await read_employee_id(scope, employee_id),
        start_date=start_date,
        end_date=end_date,
    )


# =========================================================
# PUBLIC EXPORTS
# =========================================================


__all__ = [
    "ATTENDANCE_WRITE_ROLES",
    "get_scope_role",
    "get_scope_actor_user_id",
    "require_attendance_write_access",
    "get_attendance_service",
    "router",
]