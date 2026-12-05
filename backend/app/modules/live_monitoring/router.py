from __future__ import annotations

import uuid
from datetime import datetime
from typing import (
    Annotated,
    Any,
)

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)

from app.core.exceptions import (
    ValidationError,
)
from app.modules.live_monitoring.access import (
    resolve_live_monitoring_access,
)
from app.modules.live_monitoring.schemas import (
    LiveMonitoringCapabilitiesResponse,
    LiveScreenActivateRequest,
    LiveScreenDecision,
    LiveScreenEndRequest,
    LiveScreenRequestCreate,
    LiveScreenResponse,
    ScreenshotAgentComplete,
    ScreenshotAgentDeny,
    ScreenshotAgentFail,
    ScreenshotListResponse,
    ScreenshotMediaResponse,
    ScreenshotRequestCreate,
    ScreenshotResponse,
)
from app.modules.live_monitoring.phase17 import (
    SCREENSHOT_ALLOWED_STATUSES,
    create_screenshot_download_url,
    effective_retention_start,
    record_screenshot_audit,
)
from app.modules.monitoring_admin.service import (
    MonitoringAdminService,
)
from app.modules.live_monitoring.service import (
    LiveMonitoringNotFoundError,
    LiveMonitoringPermissionError,
    LiveMonitoringService,
)
from app.modules.tenant_api.dependencies import (
    get_authorized_tenant_context,
)


router = APIRouter(
    prefix=(
        "/workspaces/"
        "{workspace_id}/live-monitoring"
    ),
    tags=[
        "live-monitoring",
    ],
)


TenantContext = Annotated[
    Any,
    Depends(
        get_authorized_tenant_context
    ),
]


async def _access(
    *,
    workspace_id: uuid.UUID,
    context: Any,
):
    return await (
        resolve_live_monitoring_access(
            workspace_id=workspace_id,
            context=context,
        )
    )


def _service(
    context: Any,
) -> LiveMonitoringService:
    return LiveMonitoringService(
        context.tenant_session
    )


def _http_error(
    exc: Exception,
) -> HTTPException:
    if isinstance(
        exc,
        LiveMonitoringNotFoundError,
    ):
        return HTTPException(
            status_code=404,
            detail=str(
                exc
            ),
        )

    if isinstance(
        exc,
        LiveMonitoringPermissionError,
    ):
        return HTTPException(
            status_code=403,
            detail=str(
                exc
            ),
        )

    if isinstance(
        exc,
        ValidationError,
    ):
        return HTTPException(
            status_code=422,
            detail=str(
                exc
            ),
        )

    raise exc


@router.post(
    "/screenshots",
    response_model=ScreenshotResponse,
)
async def request_screenshot(
    workspace_id: uuid.UUID,
    payload: ScreenshotRequestCreate,
    context: TenantContext,
) -> ScreenshotResponse:
    access = await _access(
        workspace_id=workspace_id,
        context=context,
    )

    try:
        return await (
            _service(
                context
            )
            .request_screenshot(
                access=access,
                payload=payload,
            )
        )

    except (
        ValidationError,
        LiveMonitoringNotFoundError,
        LiveMonitoringPermissionError,
    ) as exc:
        raise _http_error(
            exc
        ) from exc


@router.get(
    "/screenshots",
    response_model=ScreenshotListResponse,
)
async def list_screenshots(
    workspace_id: uuid.UUID,
    context: TenantContext,

    employee_id: uuid.UUID | None = Query(
        default=None,
    ),

    device_id: uuid.UUID | None = Query(
        default=None,
    ),

    status_filter: str | None = Query(
        default=None,
        alias="status",
        max_length=32,
    ),

    start_at: datetime | None = Query(
        default=None,
    ),

    end_at: datetime | None = Query(
        default=None,
    ),

    limit: int = Query(
        default=100,
        ge=1,
        le=500,
    ),

    offset: int = Query(
        default=0,
        ge=0,
    ),
) -> ScreenshotListResponse:
    access = await _access(
        workspace_id=workspace_id,
        context=context,
    )

    if status_filter is not None:
        status_filter = (
            status_filter
            .strip()
            .lower()
        )

        if (
            status_filter
            not in SCREENSHOT_ALLOWED_STATUSES
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    "Invalid screenshot status."
                ),
            )

    policy = await (
        MonitoringAdminService(
            tenant_session=(
                context.tenant_session
            ),
            workspace_id=workspace_id,
        )
        .policy()
    )

    effective_start = (
        effective_retention_start(
            requested_start=start_at,
            retention_days=(
                policy
                .screenshot_retention_days
            ),
        )
    )

    try:
        result = await (
            _service(
                context
            )
            .list_screenshots_history(
                access=access,
                employee_id=employee_id,
                device_id=device_id,
                status=status_filter,
                start_at=effective_start,
                end_at=end_at,
                limit=limit,
                offset=offset,
            )
        )

        await record_screenshot_audit(
            control_session=(
                context.control_session
            ),
            workspace_id=workspace_id,
            actor_user_id=(
                access.actor_user_id
            ),
            action=(
                "screenshot.history.view"
            ),
            event_data={
                "employee_id": employee_id,
                "device_id": device_id,
                "status": status_filter,
                "start_at": effective_start,
                "end_at": end_at,
                "result_count": len(
                    result.items
                ),
            },
        )

        return result

    except (
        ValidationError,
        LiveMonitoringPermissionError,
    ) as exc:
        raise _http_error(
            exc
        ) from exc


@router.post(
    "/screenshots/{request_id}/complete",
    response_model=ScreenshotResponse,
)
async def complete_screenshot(
    workspace_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: ScreenshotAgentComplete,
    context: TenantContext,
) -> ScreenshotResponse:
    access = await _access(
        workspace_id=workspace_id,
        context=context,
    )

    try:
        return await (
            _service(
                context
            )
            .complete_screenshot(
                access=access,
                request_id=request_id,
                payload=payload,
            )
        )

    except (
        ValidationError,
        LiveMonitoringNotFoundError,
        LiveMonitoringPermissionError,
    ) as exc:
        raise _http_error(
            exc
        ) from exc


@router.post(
    "/screenshots/{request_id}/deny",
    response_model=ScreenshotResponse,
)
async def deny_screenshot(
    workspace_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: ScreenshotAgentDeny,
    context: TenantContext,
) -> ScreenshotResponse:
    access = await _access(
        workspace_id=workspace_id,
        context=context,
    )

    try:
        return await (
            _service(
                context
            )
            .deny_screenshot(
                access=access,
                request_id=request_id,
                payload=payload,
            )
        )

    except (
        ValidationError,
        LiveMonitoringNotFoundError,
        LiveMonitoringPermissionError,
    ) as exc:
        raise _http_error(
            exc
        ) from exc


@router.post(
    "/screenshots/{request_id}/fail",
    response_model=ScreenshotResponse,
)
async def fail_screenshot(
    workspace_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: ScreenshotAgentFail,
    context: TenantContext,
) -> ScreenshotResponse:
    access = await _access(
        workspace_id=workspace_id,
        context=context,
    )

    try:
        return await (
            _service(
                context
            )
            .fail_screenshot(
                access=access,
                request_id=request_id,
                payload=payload,
            )
        )

    except (
        ValidationError,
        LiveMonitoringNotFoundError,
        LiveMonitoringPermissionError,
    ) as exc:
        raise _http_error(
            exc
        ) from exc


@router.post(
    "/screenshots/{request_id}/media",
    response_model=ScreenshotMediaResponse,
)
async def screenshot_media(
    workspace_id: uuid.UUID,
    request_id: uuid.UUID,
    context: TenantContext,
) -> ScreenshotMediaResponse:
    access = await _access(
        workspace_id=workspace_id,
        context=context,
    )

    try:
        object_key = await (
            _service(
                context
            )
            .get_screenshot_media_object_key(
                access=access,
                request_id=request_id,
            )
        )

        (
            download_url,
            expires_in_seconds,
        ) = create_screenshot_download_url(
            object_key=object_key
        )

        await record_screenshot_audit(
            control_session=(
                context.control_session
            ),
            workspace_id=workspace_id,
            actor_user_id=(
                access.actor_user_id
            ),
            action=(
                "screenshot.media.view"
            ),
            target_id=request_id,
        )

        return ScreenshotMediaResponse(
            request_id=request_id,
            download_url=download_url,
            expires_in_seconds=(
                expires_in_seconds
            ),
        )

    except (
        ValidationError,
        LiveMonitoringNotFoundError,
        LiveMonitoringPermissionError,
    ) as exc:
        raise _http_error(
            exc
        ) from exc


@router.post(
    "/live-sessions",
    response_model=LiveScreenResponse,
)
async def request_live_screen(
    workspace_id: uuid.UUID,
    payload: LiveScreenRequestCreate,
    context: TenantContext,
) -> LiveScreenResponse:
    access = await _access(
        workspace_id=workspace_id,
        context=context,
    )

    from app.modules.live_monitoring.owner_dashboard import guard_manual_request
    await guard_manual_request(context, access, payload.device_id)
    try:
        # Current service commits manual requests itself; preserve its transaction contract.
        return await _service(context).request_live_screen(access=access, payload=payload)

    except (
        ValidationError,
        LiveMonitoringNotFoundError,
        LiveMonitoringPermissionError,
    ) as exc:
        raise _http_error(
            exc
        ) from exc


@router.post(
    "/live-sessions/{session_id}/decision",
    response_model=LiveScreenResponse,
)
async def decide_live_screen(
    workspace_id: uuid.UUID,
    session_id: uuid.UUID,
    payload: LiveScreenDecision,
    context: TenantContext,
) -> LiveScreenResponse:
    access = await _access(
        workspace_id=workspace_id,
        context=context,
    )

    try:
        return await (
            _service(
                context
            )
            .decide_live_screen(
                access=access,
                session_id=session_id,
                payload=payload,
            )
        )

    except (
        ValidationError,
        LiveMonitoringNotFoundError,
        LiveMonitoringPermissionError,
    ) as exc:
        raise _http_error(
            exc
        ) from exc


@router.post(
    "/live-sessions/{session_id}/activate",
    response_model=LiveScreenResponse,
)
async def activate_live_screen(
    workspace_id: uuid.UUID,
    session_id: uuid.UUID,
    payload: LiveScreenActivateRequest,
    context: TenantContext,
) -> LiveScreenResponse:
    access = await _access(
        workspace_id=workspace_id,
        context=context,
    )

    try:
        return await (
            _service(
                context
            )
            .activate_live_screen(
                access=access,
                session_id=session_id,
                payload=payload,
            )
        )

    except (
        ValidationError,
        LiveMonitoringNotFoundError,
        LiveMonitoringPermissionError,
    ) as exc:
        raise _http_error(
            exc
        ) from exc


@router.post(
    "/live-sessions/{session_id}/end",
    response_model=LiveScreenResponse,
)
async def end_live_screen(
    workspace_id: uuid.UUID,
    session_id: uuid.UUID,
    payload: LiveScreenEndRequest,
    context: TenantContext,
) -> LiveScreenResponse:
    access = await _access(
        workspace_id=workspace_id,
        context=context,
    )

    try:
        return await (
            _service(
                context
            )
            .end_live_screen(
                access=access,
                session_id=session_id,
                payload=payload,
            )
        )

    except (
        ValidationError,
        LiveMonitoringNotFoundError,
        LiveMonitoringPermissionError,
    ) as exc:
        raise _http_error(
            exc
        ) from exc


# V16_OWNER_INLINE_VIEWER: owner-scoped discovery of an existing, approved screen session.
# This endpoint NEVER requests or activates screen capture. It does not expose
# frames: the existing native-frame endpoint performs its own authorization.
from sqlalchemy import select as _viewer_select
from app.modules.live_monitoring.access import can_access_employee as _viewer_can_access_employee
from app.modules.live_monitoring.models import LiveScreenSession as _ViewerLiveScreenSession
from datetime import datetime as _viewer_datetime, timezone as _viewer_timezone

@router.get("/current-session")
async def current_live_screen_for_owner(
    workspace_id: uuid.UUID,
    employee_id: uuid.UUID,
    device_id: uuid.UUID,
    context: TenantContext,
):
    access = await _access(workspace_id=workspace_id, context=context)
    if not access.can_request_live_screen or not _viewer_can_access_employee(
        access=access, employee_id=employee_id,
    ):
        raise HTTPException(status_code=403, detail="Not authorized to view this employee")
    # The existing /live-sessions/{id}/native-frame route requires the requester
    # to be the same owner: we return only sessions that same owner can view.
    now = _viewer_datetime.now(_viewer_timezone.utc)
    query = (
        _viewer_select(_ViewerLiveScreenSession)
        .where(
            _ViewerLiveScreenSession.employee_id == employee_id,
            _ViewerLiveScreenSession.device_id == device_id,
            _ViewerLiveScreenSession.requested_by_user_id == access.actor_user_id,
            _ViewerLiveScreenSession.status.in_(("requested", "accepted", "active")),
            _ViewerLiveScreenSession.expires_at > now,
        )
        .order_by(_ViewerLiveScreenSession.created_at.desc(), _ViewerLiveScreenSession.id.desc())
        .limit(1)
    )
    current = await context.tenant_session.scalar(query)
    if current is None:
        return {"session": None}
    return {"session": {
        "session_id": str(current.id),
        "employee_id": str(current.employee_id),
        "device_id": str(current.device_id),
        "status": current.status,
    }}

@router.get(
    "/live-sessions/{session_id}",
    response_model=LiveScreenResponse,
)
async def get_live_screen(
    workspace_id: uuid.UUID,
    session_id: uuid.UUID,
    context: TenantContext,
) -> LiveScreenResponse:
    access = await _access(
        workspace_id=workspace_id,
        context=context,
    )

    try:
        return await (
            _service(
                context
            )
            .get_live_screen(
                access=access,
                session_id=session_id,
            )
        )

    except (
        ValidationError,
        LiveMonitoringNotFoundError,
        LiveMonitoringPermissionError,
    ) as exc:
        raise _http_error(
            exc
        ) from exc


@router.get(
    "/capabilities",
    response_model=(
        LiveMonitoringCapabilitiesResponse
    ),
)
async def live_monitoring_capabilities(
    workspace_id: uuid.UUID,
    context: TenantContext,
) -> LiveMonitoringCapabilitiesResponse:
    await _access(
        workspace_id=workspace_id,
        context=context,
    )

    return (
        LiveMonitoringService
        .capabilities()
    )


__all__ = [
    "router",
]

# NATIVE_HTTP_GATEWAY_V1: authenticated owner snapshot, never raw token access.
import base64 as _native_base64
from datetime import datetime as _native_datetime, timezone as _native_timezone
from app.modules.live_monitoring.models import LiveScreenSession as _NativeSession
from app.modules.live_monitoring.native_http_gateway import snapshot as _native_snapshot
from app.modules.live_monitoring.native_http_gateway import revoke as _native_revoke
from app.modules.live_monitoring.native_frame_relay import RelayError as _NativeRelayError

@router.get("/live-sessions/{session_id}/native-frame")
async def native_frame_for_owner(
    workspace_id: uuid.UUID, session_id: uuid.UUID, context: TenantContext, response: Response,
    after: int = Query(default=0, ge=0),
):
    response.headers["Cache-Control"] = "no-store"
    access = await _access(workspace_id=workspace_id, context=context)
    item = await context.tenant_session.get(_NativeSession, session_id)
    from app.modules.live_monitoring.access import can_access_employee
    from app.modules.live_monitoring.native_authorization import native_eligible, explicit_native_approval
    from app.modules.desktop_agent.models import DesktopAgentDevice
    from app.modules.live_monitoring.auto_lease import enforce_auto_lease
    if item is None or item.requested_by_user_id != access.actor_user_id or not access.can_request_live_screen or not can_access_employee(access=access, employee_id=item.employee_id):
        raise HTTPException(status_code=403, detail="Not authorized for this session")
    # Recheck the plan entitlement on every frame read, not just dashboard discovery.
    from app.modules.live_monitoring.owner_dashboard import require_dashboard_access
    await require_dashboard_access(context, access)
    now = _native_datetime.now(_native_timezone.utc)
    desktop = await context.tenant_session.get(DesktopAgentDevice, item.device_id)
    valid = (item.status == "active" and item.expires_at > now and explicit_native_approval(item)
             and await native_eligible(context.tenant_session, desktop, employee_id=item.employee_id)
             and await enforce_auto_lease(context.tenant_session, workspace_id=workspace_id, live_session_id=item.id))
    if not valid:
        await _native_revoke(str(workspace_id), str(session_id))
        return {"status": "inactive", "sequence": after, "jpeg_base64": None}
    ttl = max(1, int((item.expires_at - now).total_seconds()))
    try:
        seq, frame = await _native_snapshot(str(workspace_id), str(session_id), str(item.employee_id),
            str(item.device_id), ttl, after)
    except _NativeRelayError:
        raise HTTPException(status_code=409, detail="Native media unavailable")
    return {"status": "active", "sequence": seq,
            "jpeg_base64": _native_base64.b64encode(frame).decode("ascii") if frame else None}


# Explicit request dashboard; the existing native-frame route remains the only media path.
from app.modules.live_monitoring.owner_dashboard import read_dashboard, stop_own_request

@router.get("/native-dashboard")
async def native_dashboard(workspace_id: uuid.UUID, context: TenantContext, response: Response,
                           search: str = Query(default="", max_length=80),
                           limit: int = Query(default=8, ge=1, le=8),
                           offset: int = Query(default=0, ge=0, le=100000),
                           device_id: uuid.UUID | None = Query(default=None)):
    access = await _access(workspace_id=workspace_id, context=context)
    response.headers["Cache-Control"] = "no-store"
    return await read_dashboard(context, access, search, limit, offset, device_id)

@router.post("/native-dashboard/{session_id}/stop")
async def native_dashboard_stop(workspace_id: uuid.UUID, session_id: uuid.UUID, context: TenantContext):
    access = await _access(workspace_id=workspace_id, context=context)
    return await stop_own_request(context, access, session_id)

# Revocation-only compatibility: do not register the old auto-flow router.
from app.modules.auth.permissions import get_current_session_id as _approval_session_id
from app.modules.live_monitoring.legacy_approval import (
    RevokeApprovalPayload, read_legacy_approval, revoke_legacy_approval,
)

@router.get("/auto-flow/saved-approval")
async def read_saved_approval_compat(workspace_id: uuid.UUID, context: TenantContext,
                                    login_id: uuid.UUID = Depends(_approval_session_id)):
    return await read_legacy_approval(context, login_id)

@router.put("/auto-flow/saved-approval")
async def revoke_saved_approval_compat(workspace_id: uuid.UUID, context: TenantContext,
                                      payload: RevokeApprovalPayload,
                                      login_id: uuid.UUID = Depends(_approval_session_id)):
    return await revoke_legacy_approval(context, login_id, payload)
