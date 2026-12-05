from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import func, select

from app.config import settings
from app.db.tenant import tenant_session, validate_tenant_cluster_key, validate_tenant_database_name
from app.db.tenant_models import TenantMetadata
from app.modules.devices.models import Device
from app.modules.workspaces.models import Workspace, WorkspaceMembership, TenantDatabaseRegistry

from .account_service import AccountBillingService
from .plans import get_plan_definition, PlanCode
from .enums import SubscriptionStatus
from .repository import BillingRepository
from .payment_policy import effective_status
from .purchased_devices import resolved_device_limit
from .exemptions import is_billing_exempt


async def workspace_account(db, workspace_id, user_id=None):
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None or not workspace.is_active or workspace.status == "archived":
        raise HTTPException(404, "Workspace not found.")
    if user_id is not None:
        member = await db.scalar(select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.status == "active",
        ))
        if member is None:
            raise HTTPException(403, "Active workspace membership is required.")
    return workspace.created_by_user_id


async def workspace_status(db, workspace_id, user_id):
    owner_id = await workspace_account(db, workspace_id, user_id)
    membership = await db.scalar(select(WorkspaceMembership).where(
        WorkspaceMembership.workspace_id == workspace_id,
        WorkspaceMembership.user_id == user_id,
        WorkspaceMembership.status == "active",
    ))
    role = str(membership.role_key).strip().lower().replace("-", "_").replace(" ", "_")
    manager = role in {"owner", "admin", "senior", "senior_manager"}
    code, status = await AccountBillingService().get_effective_subscription(db, user_id=owner_id)
    exempt = await is_billing_exempt(db, owner_id) or await is_billing_exempt(db, user_id)
    if exempt:
        code, status = PlanCode.BUSINESS, SubscriptionStatus.ACTIVE
    active = status.value in {"active", "trialing"} and code.value != "free"
    plan = get_plan_definition(code)
    plus = code.value in {"professional", "business"}
    return {
        "workspace_id": workspace_id, "plan_code": code, "status": status,
        "can_manage_billing": manager, "restricted": not active,
        "billing_exempt": exempt,
        "features": {
            "payroll": active, "reports": active, "meetings": active,
            "monitoring": active and plan.monitoring_enabled,
            "live_screen": active and plan.live_screen_enabled,
            "channels": active and plus, "ai_assistance": active and plus,
            "advanced_analytics": active and plan.advanced_analytics_enabled,
        },
    }


async def require_workspace_access(db, workspace_id, user_id):
    state = await workspace_status(db, workspace_id, user_id)
    if state['restricted']:
        manager = state['can_manage_billing']
        raise HTTPException(402 if manager else 403, {
            'code': 'WORKSPACE_SUBSCRIPTION_REQUIRED' if manager else 'WORKSPACE_UNAVAILABLE',
            'message': 'Choose or renew a workspace plan to continue.' if manager else 'Workspace access is currently unavailable.',
            'can_manage_billing': manager,
        })
    return state


async def require_workspace_feature(db, workspace_id, user_id, feature):
    """Billing gate supplements RBAC; it never replaces permission checks."""
    result = await workspace_status(db, workspace_id, user_id)
    if not result["features"].get(feature, False):
        raise HTTPException(402, {
            "code": "WORKSPACE_SUBSCRIPTION_REQUIRED",
            "message": "Renew or upgrade the workspace subscription.",
        })


async def count_devices_by_workspace(db, owner_id):
    rows = (await db.execute(select(Workspace, TenantDatabaseRegistry).join(
        TenantDatabaseRegistry, TenantDatabaseRegistry.workspace_id == Workspace.id,
        isouter=True,
    ).where(Workspace.created_by_user_id == owner_id,
            Workspace.is_active.is_(True), Workspace.status != "archived"))).all()
    counts = {}
    for workspace, registry in rows:
        if registry is None or registry.status != "ready":
            raise HTTPException(503, "Device allowance cannot be verified while a workspace is not ready.")
        async with tenant_session(
            validate_tenant_database_name(registry.database_name),
            cluster_key=validate_tenant_cluster_key(registry.cluster_key),
        ) as tenant:
            identity = list((await tenant.scalars(select(TenantMetadata))).all())
            if len(identity) != 1 or identity[0].workspace_id != workspace.id or not identity[0].is_active:
                raise HTTPException(503, "Tenant identity could not be verified.")
            # Offline/disabled devices still consume a registered device slot.
            counts[str(workspace.id)] = {"name": workspace.name, "registered": int(await tenant.scalar(select(func.count(Device.id)).where(
                Device.status != "revoked",
            )) or 0)}
    return counts


async def count_devices(db, owner_id):
    return sum(row["registered"] for row in (await count_devices_by_workspace(db, owner_id)).values())


def device_limit(code):
    return {"starter": settings.billing_starter_device_limit,
            "professional": settings.billing_professional_device_limit,
            "business": settings.billing_advanced_device_limit}.get(code.value)


async def account_device_entitlement(db, owner_id):
    """One authoritative source for capacity, enrollment, and workspace allocation."""
    if await is_billing_exempt(db, owner_id):
        return PlanCode.BUSINESS, SubscriptionStatus.ACTIVE, True, None
    subscription = await BillingRepository().get_subscription_for_user(db, user_id=owner_id)
    if subscription is None:
        return PlanCode.FREE, SubscriptionStatus.NONE, False, None
    code = subscription.plan_code
    status = SubscriptionStatus(effective_status(subscription.status, subscription.current_period_end))
    try:
        limit = resolved_device_limit(subscription, device_limit(code))
    except ValueError as exc:
        raise HTTPException(503, "Device allowance requires billing review.") from exc
    return code, status, False, limit


async def require_device_capacity(db, workspace_id):
    owner_id = await workspace_account(db, workspace_id)
    code, status, exempt, limit = await account_device_entitlement(db, owner_id)
    if exempt:
        return
    if status.value not in {"active", "trialing"}:
        raise HTTPException(402, "The workspace subscription must be renewed.")
    if limit is None:
        raise HTTPException(409, "The device allowance is not configured.")
    counts = await count_devices_by_workspace(db, owner_id)
    if sum(row['registered'] for row in counts.values()) >= limit:
        raise HTTPException(409, "The billing account device limit has been reached.")
    from .device_allocations import stored_allocation, enforce_allocation
    if str(workspace_id) not in counts:
        raise HTTPException(503, "Workspace capacity cannot be verified.")
    _, limits = await stored_allocation(db, owner_id)
    enforce_allocation(limits, workspace_id, counts[str(workspace_id)]['registered'], limit)
