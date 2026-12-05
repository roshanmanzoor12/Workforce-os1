from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_control_db
from app.modules.auth.models import User
from app.modules.auth.permissions import get_current_user
from app.modules.billing.workspace_billing import (
    count_devices_by_workspace, account_device_entitlement, workspace_account, workspace_status,
)

from app.modules.billing.device_allocations import stored_allocation
from app.modules.billing.device_availability import workspace_availability

router = APIRouter(
    prefix="/workspaces/{workspace_id}/devices",
    tags=["Devices"],
)

class DeviceCapacityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace_id: uuid.UUID
    plan_code: str
    subscription_status: str
    licensed_slots: int | None = Field(default=None, ge=0)
    registered_devices: int = Field(ge=0)
    available_slots: int | None = Field(default=None, ge=0)
    account_available_slots: int | None = Field(default=None, ge=0)
    workspace_registered_devices: int = Field(ge=0)
    workspace_allocated_slots: int | None = Field(default=None, ge=0)
    allocation_enabled: bool
    can_enroll: bool
    billing_exempt: bool


@router.get("/capacity", response_model=DeviceCapacityResponse)
async def device_capacity(
    workspace_id: uuid.UUID,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_control_db)],
) -> DeviceCapacityResponse:
    # A validated, active workspace membership is mandatory.
    owner_id = await workspace_account(db, workspace_id, user_id=current_user.id)
    state = await workspace_status(db, workspace_id, current_user.id)

    # Licensing is the billing OWNER's entitlement, not the viewing user's exemption.
    plan, status, exempt, limit = await account_device_entitlement(db, owner_id)
    counts = await count_devices_by_workspace(db, owner_id)
    _, limits = (0, None) if exempt else await stored_allocation(db, owner_id)
    active = not state["restricted"] and (exempt or status.value in {"active", "trialing"})
    try:
        capacity = workspace_availability(
            account_limit=limit,
            counts={k: v["registered"] for k, v in counts.items()},
            workspace_id=workspace_id, limits=limits, active=active, exempt=exempt,
        )
    except ValueError as exc:
        raise HTTPException(503, "Workspace capacity cannot be verified.") from exc
    response.headers["Cache-Control"] = "no-store"
    return DeviceCapacityResponse(workspace_id=workspace_id, plan_code=plan.value,
                                  subscription_status=status.value, billing_exempt=exempt, **capacity)
