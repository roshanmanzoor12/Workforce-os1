from __future__ import annotations

from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_control_db
from app.modules.auth.models import User
from app.modules.auth.permissions import (
    get_current_verified_user,
)

from .access_schemas import (
    WorkspaceCreationAccessResponse,
)
from .api_schemas import (
    AccountEntitlementsPublic,
    BillingPlansResponse,
    CurrentSubscriptionPublic,
)
from .api_service import BillingAPIService


router = APIRouter(
    prefix="/billing",
    tags=["Billing"],
)


ControlDB = Annotated[
    AsyncSession,
    Depends(get_control_db),
]


VerifiedUser = Annotated[
    User,
    Depends(get_current_verified_user),
]


def get_billing_api_service(
    db: ControlDB,
) -> BillingAPIService:
    return BillingAPIService(
        db
    )


BillingAPI = Annotated[
    BillingAPIService,
    Depends(get_billing_api_service),
]


@router.get(
    "/plans",
    response_model=BillingPlansResponse,
    status_code=status.HTTP_200_OK,
    summary="List WorkforceOS plans",
)
async def list_plans(
    billing: BillingAPI,
) -> BillingPlansResponse:
    return billing.list_plans()


@router.get(
    "/subscription",
    response_model=CurrentSubscriptionPublic,
    status_code=status.HTTP_200_OK,
    summary="Get current account subscription",
)
async def get_current_subscription(
    billing: BillingAPI,
    current_user: VerifiedUser,
) -> CurrentSubscriptionPublic:
    return await billing.get_current_subscription(
        user_id=current_user.id
    )


@router.get(
    "/entitlements",
    response_model=AccountEntitlementsPublic,
    status_code=status.HTTP_200_OK,
    summary="Get current account entitlements",
)
async def get_current_entitlements(
    billing: BillingAPI,
    current_user: VerifiedUser,
) -> AccountEntitlementsPublic:
    return await billing.get_current_entitlements(
        user_id=current_user.id
    )


@router.get(
    "/workspace-access",
    response_model=WorkspaceCreationAccessResponse,
    status_code=status.HTTP_200_OK,
    summary="Check workspace creation access",
)
async def get_workspace_creation_access(
    billing: BillingAPI,
    current_user: VerifiedUser,
) -> WorkspaceCreationAccessResponse:
    return await billing.get_workspace_creation_access(
        user_id=current_user.id
    )


__all__ = [
    "router",
]


from .payments_router import router as payments_router

router.include_router(payments_router)



# WFOS_UNIFIED_V11: only the authenticated account owner's own billing totals.
@router.get("/device-capacity")
async def account_device_capacity(db: ControlDB, current_user: VerifiedUser):
    from .workspace_billing import count_devices, account_device_entitlement
    owner = current_user.id
    code, status, exempt, limit = await account_device_entitlement(db, owner)
    total = await count_devices(db, owner)
    active = status.value in {"active", "trialing"}
    from fastapi.responses import JSONResponse
    return JSONResponse({"plan": code.value, "subscription_status": status.value, "registered_devices": total, "device_limit": limit, "available_devices": None if limit is None else max(0, limit-total), "billing_exempt": exempt, "can_enroll_within_account_cap": exempt or (active and limit is not None and total < limit)}, headers={"Cache-Control": "no-store"})


# Account owner is always derived from authenticated user, never client input.
from .device_allocations import AllocationInput, allocation_state, publish_allocation

@router.get("/device-allocations")
async def read_device_allocations(db: ControlDB, current_user: VerifiedUser):
    from fastapi.responses import JSONResponse
    return JSONResponse(await allocation_state(db, current_user.id), headers={"Cache-Control": "no-store"})

@router.put("/device-allocations")
async def update_device_allocations(payload: AllocationInput, db: ControlDB, current_user: VerifiedUser):
    from fastapi.responses import JSONResponse
    state = await publish_allocation(db, current_user.id, payload)
    await db.commit()
    return JSONResponse(state, headers={"Cache-Control": "no-store"})
