"""Opt-in scheduled reports and read-only retention audit using authorized tenant services.
Run as the backend operator. No monitoring activation, new collection, or owner impersonation via HTTP.
The configured owner must explicitly authorize scheduled reviews for this workspace.
"""
from __future__ import annotations
import argparse
import asyncio
import json
from datetime import datetime, timedelta, timezone
from uuid import UUID


def completed_windows(now):
    if now.tzinfo is None:
        raise ValueError("Timezone-aware clock required")
    today = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    monday = today - timedelta(days=today.weekday())
    return [("daily", today - timedelta(days=1), today),
            ("weekly", monday - timedelta(days=7), monday)]


def eligible_policy(policy, start):
    if not policy or not policy["enabled"]:
        return False
    published = policy["published_at"]
    if published.tzinfo is None:
        published = published.replace(tzinfo=timezone.utc)
    return published <= start


async def run_workspace(workspace_id, owner_id, *, reviews=False, retention_audit=False, plan=False):
    from sqlalchemy import select, text, func
    from app.core.database import ControlSessionLocal
    from app.db.tenant_context import authorized_tenant_session
    from app.db.tenant_dependency import TenantRequestScope
    from app.modules.auth.models import User
    from app.modules.employees.models import Employee
    from app.modules.reports.execution import ReportExecutionService
    from app.modules.reports.permissions import resolve_reports_access
    from app.modules.reports import occupation_policy_store as store
    from app.modules.monitoring_admin.repository import MonitoringAdminRepository
    from app.modules.live_monitoring.models import ScreenshotCaptureRequest
    from app.modules.workspace_permissions.permissions import WorkspacePermission as P
    from app.modules.workspace_permissions.service import WorkspacePermissionService
    from app.modules.billing.workspace_billing import require_workspace_access

    counts = {"workspace_id": str(workspace_id), "reviews_run": 0, "alerts_created": 0,
              "reviews_skipped": 0, "retention_expired_rows": None,
              "retention_expired_media_rows": None, "retention_policy_days": None,
              "plan_only": plan, "review_writes_enabled": reviews and not plan}
    # Dedicated control transaction, separate from tenant commits. Avoid overlapping scheduled runs.
    async with ControlSessionLocal() as guard:
        lock = await guard.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"),
                                  {"key": f"wfos-maintenance:{workspace_id}"})
        if not lock:
            raise RuntimeError("Maintenance already running for this workspace")
        async with ControlSessionLocal() as control:
            owner = await control.get(User, owner_id)
            if owner is None or not owner.is_active or owner.is_locked or not owner.is_email_verified:
                raise PermissionError("Configured owner is not an active verified account")
            async with authorized_tenant_session(control, workspace_id=workspace_id, user_id=owner_id) as (context, tenant):
                if context.role_key != "owner":
                    raise PermissionError("Current workspace owner required")
                scope = TenantRequestScope(context=context, session=tenant, control_session=control)
                permissions = WorkspacePermissionService(scope)
                permissions.require(P.MONITORING_SETTINGS_MANAGE.value)
                if reviews:
                    await require_workspace_access(control, workspace_id, owner_id)
                    service = ReportExecutionService(workspace_id=workspace_id, scope=scope,
                                                     reports_access=resolve_reports_access(scope))
                    await store.authorize(service, True)
                    employees = [] if plan else (await tenant.execute(select(Employee.id, Employee.job_title).where(
                        Employee.is_active.is_(True), Employee.employment_status == "active",
                        Employee.job_title.is_not(None)).order_by(Employee.id))).all()
                    windows = completed_windows(datetime.now(timezone.utc))
                    for employee_id, title in employees:
                        try:
                            key = store.occupation_key(title)
                        except ValueError:
                            counts["reviews_skipped"] += len(windows)
                            continue
                        for _, start, end in windows:
                            policy = await store.latest(tenant, key)
                            if not eligible_policy(policy, start):
                                counts["reviews_skipped"] += 1
                                continue
                            outcome = await store.run_saved_review(service, store.RunInput(
                                employee_id=employee_id, policy_id=policy["id"], start_at=start, end_at=end))
                            counts["reviews_run"] += 1
                            counts["alerts_created"] += outcome["created_alerts"]
                if retention_audit:
                    policy = await MonitoringAdminRepository(tenant).get_policy()
                    if policy is None:
                        raise RuntimeError("Explicit saved retention policy required; no default created")
                    days = policy.screenshot_retention_days
                    if not isinstance(days, int) or not 1 <= days <= 3650:
                        raise RuntimeError("Invalid retention days")
                    # Existing completion API accepts arbitrary storage_object_key; no
                    # established tenant-owned media namespace was found in the export.
                    # Do NOT automate physical deletion on that contract.
                    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
                    table = ScreenshotCaptureRequest.__table__
                    counts["retention_policy_days"] = days
                    counts["retention_expired_rows"] = await tenant.scalar(select(func.count()).select_from(table).where(table.c.requested_at < cutoff))
                    counts["retention_expired_media_rows"] = await tenant.scalar(select(func.count()).select_from(table).where(table.c.requested_at < cutoff, table.c.storage_object_key.is_not(None)))
                return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=UUID, required=True)
    parser.add_argument("--owner", type=UUID, required=True)
    parser.add_argument("--reviews", action="store_true")
    parser.add_argument("--retention-audit", action="store_true")
    parser.add_argument("--plan", action="store_true")
    args = parser.parse_args()
    result = asyncio.run(run_workspace(args.workspace, args.owner, reviews=args.reviews, retention_audit=args.retention_audit, plan=args.plan or not (args.reviews or args.retention_audit)))
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
