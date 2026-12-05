"""Additional report sections. Read existing records; never request capture or start a session."""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select

from app.modules.analytics.service import AnalyticsService
from app.modules.billing.workspace_billing import require_workspace_feature
from app.modules.live_monitoring.models import LiveScreenSession, ScreenshotCaptureRequest
from app.modules.live_monitoring.phase17 import effective_retention_start, record_screenshot_audit
from app.modules.monitoring_admin.repository import MonitoringAdminRepository
from app.modules.workspace_permissions.permissions import WorkspacePermission as P

HISTORY_LIMIT = 40


def _allowed(service, *permissions):
    return all(service.permissions.has(permission.value) for permission in permissions)


async def _feature(service, name):
    if service.scope.control_session is None:
        raise HTTPException(503, "Subscription authorization unavailable.")
    try:
        await require_workspace_feature(service.scope.control_session, service.workspace_id,
                                        service.scope.user_id, name)
    except HTTPException as exc:
        if exc.status_code == 402:
            return False
        raise
    return True


def unavailable(reason):
    return {"state": "not_available", "note": reason}


async def usage_details(service, query):
    """Use the original report's employee filter and analytics implementation."""
    required = P.ANALYTICS_SELF_READ if query.scope.value == "self" else P.ANALYTICS_ALL_READ
    if not _allowed(service, required):
        return unavailable("Additional analytics permission required.")
    if not await _feature(service, "monitoring"):
        return unavailable("Monitoring entitlement required.")
    access = await service._analytics_access(query)
    if access.employee_ids != frozenset({query.employee_id}):
        raise HTTPException(404, "Employee is not available in the selected report scope.")
    analytics = AnalyticsService(service.session)
    window = service._window(query)
    apps = await analytics.apps(workspace_id=service.workspace_id, access=access, window=window)
    sites = await analytics.websites(workspace_id=service.workspace_id, access=access, window=window)
    return {"state": "available", "note": "Existing analytics top-10 lists, not a complete event timeline. Durations use intervals starting in the selected window; app and browser time can overlap. Zero observations do not prove inactivity.",
            "applications": apps.model_dump(mode="json"), "websites": sites.model_dump(mode="json")}


def _date(value):
    return value.isoformat() if value is not None else None


async def _live_rows(session, employee, start, end):
    m = LiveScreenSession
    result = await session.execute(select(m.id, m.device_id, m.status, m.created_at,
        m.accepted_at, m.started_at, m.ended_at, m.expires_at)
        .where(m.employee_id == employee, m.created_at >= start, m.created_at < end)
        .order_by(m.created_at.desc(), m.id.desc()).limit(HISTORY_LIMIT + 1))
    rows = list(result)
    return {"state": "available", "truncated": len(rows) > HISTORY_LIMIT,
            "note": "Recorded lifecycle status only; this is not a live availability signal. Desktop IDs are companion records, not additional license seats. Requests created in the selected period only.",
            "items": [{"session_id": str(r.id), "desktop_id": str(r.device_id), "recorded_status": r.status,
                       "requested_at": _date(r.created_at), "accepted_at": _date(r.accepted_at),
                       "started_at": _date(r.started_at), "ended_at": _date(r.ended_at),
                       "expires_at": _date(r.expires_at)} for r in rows[:HISTORY_LIMIT]]}


async def _screenshot_rows(session, employee, start, end):
    m = ScreenshotCaptureRequest
    result = await session.execute(select(m.id, m.device_id, m.status, m.requested_at, m.completed_at)
        .where(m.employee_id == employee, m.requested_at >= start, m.requested_at < end)
        .order_by(m.requested_at.desc(), m.id.desc()).limit(HISTORY_LIMIT + 1))
    rows = list(result)
    return {"state": "available", "truncated": len(rows) > HISTORY_LIMIT,
            "effective_start_at": _date(start), "note": "Retained request records only. Completed status does not establish current media availability. No screenshot content or storage identifiers included.",
            "items": [{"request_id": str(r.id), "desktop_id": str(r.device_id), "recorded_status": r.status,
                       "requested_at": _date(r.requested_at), "completed_at": _date(r.completed_at)}
                      for r in rows[:HISTORY_LIMIT]]}


async def screen_history(service, query):
    # Deliberately narrower than existing live-monitoring reads: owner/workspace only.
    # Recheck the exact employee filter and separate screen feature entitlement.
    if (query.scope.value != "workspace" or service.scope.role_key != "owner" or not _allowed(
            service, P.EMPLOYEES_ALL_READ, P.DEVICES_ALL_READ, P.MONITORING_ALL_READ)):
        return unavailable("Screen history is restricted to authorized workspace owners in this release.")
    live = _allowed(service, P.MONITORING_LIVE_SCREEN)
    screenshots = _allowed(service, P.MONITORING_LIVE_VIEW)
    if not (live or screenshots):
        return unavailable("Additional Live Monitoring permission required.")
    if not await _feature(service, "live_screen"):
        return unavailable("Live Screen entitlement required.")
    if await service._filtered_employee_ids(query) != frozenset({query.employee_id}):
        raise HTTPException(404, "Employee is not available in the selected report scope.")
    result = {"state": "available", "live_sessions": unavailable("Live Screen permission required."),
              "screenshot_requests": unavailable("Screenshot history permission required.")}
    if live:
        result["live_sessions"] = await _live_rows(service.session, query.employee_id, query.start_at, query.end_at)
    if screenshots:
        # Unlike get_or_create_policy(), this read never creates a policy implicitly.
        policy = await MonitoringAdminRepository(service.session).get_policy()
        if policy is None:
            result["screenshot_requests"] = unavailable("No persisted screenshot retention policy; open existing monitoring settings first.")
        else:
            start = effective_retention_start(requested_start=query.start_at, retention_days=policy.screenshot_retention_days)
            if start >= query.end_at:
                result["screenshot_requests"] = unavailable("Selected period is outside current screenshot retention.")
            else:
                history = await _screenshot_rows(service.session, query.employee_id, start, query.end_at)
                await record_screenshot_audit(control_session=service.scope.control_session,
                    workspace_id=service.workspace_id, actor_user_id=service.scope.user_id,
                    action="screenshot.history.view", event_data={"employee_id": query.employee_id,
                    "device_id": None, "status": None, "start_at": start, "end_at": query.end_at,
                    "result_count": len(history["items"]), "source": "employee_intelligence"})
                result["screenshot_requests"] = history
    return result
