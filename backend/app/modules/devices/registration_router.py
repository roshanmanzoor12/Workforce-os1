from __future__ import annotations

from typing import Annotated
import logging

_REGISTRATION_LOG = logging.getLogger("workforceos.registration_boundary")

from fastapi import (
    APIRouter,
    Depends,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_control_db
from app.modules.devices.registration_service import (
    DeviceRegistrationService,
)
from app.modules.devices.credential_schemas import DeviceAuthenticationRequest
from pydantic import BaseModel
from app.modules.devices.schemas import (
    DeviceRegistrationRequest,
    DeviceRegistrationResponse,
)


# =========================================================
# ROUTER
# =========================================================

router = APIRouter(
    prefix="/device-registration",
    tags=["Device Registration"],
)


# =========================================================
# CONTROL DATABASE DEPENDENCY
# =========================================================

ControlDB = Annotated[
    AsyncSession,
    Depends(get_control_db),
]


# =========================================================
# REGISTRATION SERVICE
# =========================================================


def get_device_registration_service(
    db: ControlDB,
) -> DeviceRegistrationService:
    """
    Build the cross-plane registration orchestrator from the
    trusted control database session.

    The service itself resolves:

        activation code
        workspace
        tenant registry
        tenant database
        device
        device credential
        device route
    """

    return DeviceRegistrationService(
        db
    )


DeviceRegistrationServiceDependency = Annotated[
    DeviceRegistrationService,
    Depends(
        get_device_registration_service
    ),
]


# =========================================================
# PUBLIC AGENT REGISTRATION
# =========================================================


@router.post(
    "/register",
    response_model=DeviceRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register endpoint device",
)
async def register_device(
    payload: DeviceRegistrationRequest,
    service: DeviceRegistrationServiceDependency,
) -> DeviceRegistrationResponse:
    """
    First-time endpoint enrollment endpoint.

    Expected client payload:

        activation_code
        hostname
        os_name
        os_version
        architecture
        agent_version
        agent_identifier

    The endpoint deliberately accepts no:

        workspace_id
        tenant_id
        database_name
        database_url
        cluster_key
        device_uuid
        employee_id
        monitoring_profile_id

    Successful registration returns:

        Device information
        server-generated device_uuid
        one-time device_secret

    The plaintext device_secret is generated during enrollment,
    returned once, and is not stored plaintext by the backend.
    """

    # Safe instrumentation only. Do NOT log payload, activation_code,
    # agent_identifier, secrets, request headers, traceback or DB SQL parameters.
    _REGISTRATION_LOG.info("device_registration_boundary_received")
    try:
        result = await service.register_device(payload)
    except Exception as exc:
        _REGISTRATION_LOG.warning(
            "device_registration_boundary_rejected exception=%s status=%s code=%s sqlstate=%s",
            type(exc).__name__,
            getattr(exc, "status_code", 500),
            getattr(exc, "code", "UNEXPECTED_ERROR"),
            getattr(getattr(exc, "orig", None), "sqlstate", None) or "none",
        )
        raise
    _REGISTRATION_LOG.info("device_registration_boundary_completed")
    return result


class RecoveryConfirmation(BaseModel):
    confirmed: bool


@router.post("/confirm-recovery", response_model=RecoveryConfirmation)
async def confirm_existing_device_recovery(
    payload: DeviceAuthenticationRequest,
    service: DeviceRegistrationServiceDependency,
) -> RecoveryConfirmation:
    confirmed = await service.confirm_recovery(payload)
    return RecoveryConfirmation(confirmed=confirmed)


# =========================================================
# PUBLIC EXPORTS
# =========================================================


__all__ = [
    "ControlDB",
    "DeviceRegistrationServiceDependency",
    "get_device_registration_service",
    "register_device",
    "router",
]