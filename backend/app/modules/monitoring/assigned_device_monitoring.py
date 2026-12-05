"""Actual, tenant-scoped device/employee monitoring summaries for owners.

No synthetic events, screen capture, screen-companion modifications, or
monitoring permission changes. Activity/application/website totals come from
existing authenticated Agent ingestion tables.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select

from app.db.tenant_dependency import TenantScope
from app.modules.activity.models import ActivityStateEvent
from app.modules.app_tracking.models import AppUsageInterval
from app.modules.devices.models import Device
from app.modules.employees.models import Employee
from app.modules.live_monitoring.models import ScreenshotCaptureRequest, LiveScreenSession
from app.modules.website_tracking.models import WebsiteUsageInterval
from app.modules.workspace_permissions.service import WorkspacePermissionService


def _iso(value):
    return value.isoformat() if value else None


async def assigned_device_summary(scope: TenantScope):
    """Owner/admin only; do not expose coworker monitoring to self/team readers."""
    permissions = WorkspacePermissionService(scope)
    if scope.role_key not in {"owner", "admin"} or not permissions.has("monitoring.all.read"):
        raise HTTPException(403, "Owner/admin monitoring.all.read permission required.")
    screenshot_allowed = permissions.has("monitoring.live_view")
    live_allowed = permissions.has("monitoring.live_screen")
    session = scope.session
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=24)
    online_since = now - timedelta(minutes=3)
    pairs = (await session.execute(
        select(Device, Employee).outerjoin(Employee, Employee.id == Device.employee_id)
        .where(Device.status != "revoked").order_by(Device.registered_at.desc()).limit(250)
    )).all()
    device_ids = [d.id for d, _ in pairs]
    employee_ids = list({e.id for _, e in pairs if e is not None})

    if not device_ids:
        return {"generated_at": _iso(now), "window_hours": 24,
                "summary": {"registered": 0, "assigned": 0, "online": 0,
                            "reporting_activity": 0, "reporting_apps": 0, "reporting_websites": 0},
                "devices": []}

    async def counts(model, time_column):
        rows = (await session.execute(
            select(model.device_id, func.count(model.id)).where(
                model.device_id.in_(device_ids), time_column >= since,
            ).group_by(model.device_id)
        )).all()
        return {key: value for key, value in rows}

    activity_counts = await counts(ActivityStateEvent, ActivityStateEvent.observed_at)
    app_counts = await counts(AppUsageInterval, AppUsageInterval.started_at)
    website_counts = await counts(WebsiteUsageInterval, WebsiteUsageInterval.started_at)
    # These are application/website recorded intervals, not simulated productivity.
    app_seconds = dict((await session.execute(
        select(AppUsageInterval.device_id, func.coalesce(func.sum(AppUsageInterval.duration_seconds), 0))
        .where(AppUsageInterval.device_id.in_(device_ids), AppUsageInterval.started_at >= since)
        .group_by(AppUsageInterval.device_id)
    )).all())
    website_seconds = dict((await session.execute(
        select(WebsiteUsageInterval.device_id, func.coalesce(func.sum(WebsiteUsageInterval.duration_seconds), 0))
        .where(WebsiteUsageInterval.device_id.in_(device_ids), WebsiteUsageInterval.started_at >= since)
        .group_by(WebsiteUsageInterval.device_id)
    )).all())

    # Existing screen companion uses *DesktopAgentDevice* IDs, which are not
    # interchangeable with Device.id. Link its real capture/session metadata by
    # tenant Employee.id and label these totals as employee-level, not device.
    screenshot_counts = {}
    if screenshot_allowed and employee_ids:
        screenshot_counts = dict((await session.execute(
            select(ScreenshotCaptureRequest.employee_id, func.count(ScreenshotCaptureRequest.id))
            .where(ScreenshotCaptureRequest.employee_id.in_(employee_ids),
                   ScreenshotCaptureRequest.status == "completed",
                   ScreenshotCaptureRequest.completed_at >= since)
            .group_by(ScreenshotCaptureRequest.employee_id)
        )).all())
    latest_live = {}
    if live_allowed and employee_ids:
        sessions = (await session.execute(
            select(LiveScreenSession)
            .where(LiveScreenSession.employee_id.in_(employee_ids))
            .order_by(LiveScreenSession.created_at.desc()).limit(500)
        )).scalars().all()
        for session_row in sessions:
            latest_live.setdefault(session_row.employee_id, session_row.status)
    latest_activity = {}
    observations = (await session.execute(
        select(ActivityStateEvent)
        .where(ActivityStateEvent.device_id.in_(device_ids))
        .order_by(ActivityStateEvent.observed_at.desc()).limit(1000)
    )).scalars().all()
    for event in observations:
        latest_activity.setdefault(event.device_id, {"state": event.state,
            "observed_at": _iso(event.observed_at)})

    results = []
    for device, employee in pairs:
        is_online = bool(device.is_active and device.last_seen_at
                         and device.last_seen_at >= online_since)
        results.append({
            "device_id": str(device.id), "device_uuid": str(device.device_uuid),
            "hostname": device.hostname, "os": device.os_name,
            "agent_version": device.agent_version,
            "status": device.status, "online": is_online,
            "last_seen_at": _iso(device.last_seen_at),
            "employee_id": str(employee.id) if employee else None,
            "employee_user_id": str(employee.user_id) if employee and employee.user_id else None,
            "employee_name": employee.full_name if employee else None,
            "occupation": employee.job_title if employee else None,
            "last_activity": latest_activity.get(device.id),
            "activity_events_24h": int(activity_counts.get(device.id, 0)),
            "app_intervals_24h": int(app_counts.get(device.id, 0)),
            "app_seconds_24h": int(app_seconds.get(device.id, 0)),
            "website_intervals_24h": int(website_counts.get(device.id, 0)),
            "website_seconds_24h": int(website_seconds.get(device.id, 0)),
            "employee_screenshots_completed_24h": (int(screenshot_counts.get(employee.id, 0)) if employee and screenshot_allowed else None),
            "employee_live_session_status": (latest_live.get(employee.id) if employee and live_allowed else None),
            "screenshot_permission": screenshot_allowed,
            "live_screen_permission": live_allowed,
        })
    return {"generated_at": _iso(now), "window_hours": 24,
            "summary": {
                "registered": len(results),
                "assigned": sum(bool(x["employee_id"]) for x in results),
                "online": sum(x["online"] for x in results),
                "reporting_activity": sum(x["activity_events_24h"] > 0 for x in results),
                "reporting_apps": sum(x["app_intervals_24h"] > 0 for x in results),
                "reporting_websites": sum(x["website_intervals_24h"] > 0 for x in results),
            }, "devices": results}
