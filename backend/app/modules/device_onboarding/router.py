"""Authenticated, consent-based device installation invitations.

Intentional boundary: this does not silently install software or turn on monitoring.
A separate agent and signed installer are required for real Windows enrollment.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_control_db
from app.modules.auth.models import User
from app.modules.auth.permissions import get_current_user
from app.modules.billing.workspace_billing import require_device_capacity
from app.modules.devices.activation_schemas import DeviceActivationCodeCreateRequest
from app.modules.devices.activation_service import DeviceActivationService

router = APIRouter(prefix="/workspaces/{workspace_id}/device-setup", tags=["Device Setup"])
Session = Annotated[AsyncSession, Depends(get_control_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


class CreateInvitation(BaseModel):
    member_user_id: uuid.UUID
    job_function: str = Field(min_length=2, max_length=100)
    installation_method: Literal["employee", "managed"] = "employee"


class Invitation(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    member_user_id: uuid.UUID
    job_function: str
    installation_method: str
    status: str
    expires_at: datetime
    created_at: datetime
    accepted_at: datetime | None = None
    approved_at: datetime | None = None
    issued_at: datetime | None = None
    registered_device_uuid: uuid.UUID | None = None
    tenant_device_id: uuid.UUID | None = None
    registered_employee_id: uuid.UUID | None = None
    enrolled_at: datetime | None = None
    recovery_authorized_device_uuid: uuid.UUID | None = None
    recovery_authorized_at: datetime | None = None
    recovery_pending_expires_at: datetime | None = None
    recovery_confirmed_at: datetime | None = None
    retry_count: int = 0


class InvitationList(BaseModel):
    invitations: list[Invitation]


class EnrollmentSecret(BaseModel):
    activation_code: str
    expires_at: datetime
    instructions: str = "Enter this code in the approved Workforce OS Windows Agent enrollment flow."


async def _membership(db: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID) -> str:
    role = await db.scalar(text("""
        SELECT role_key FROM workspace_memberships
        WHERE workspace_id=:w AND user_id=:u AND status='active'
    """), {"w": workspace_id, "u": user_id})
    if role is None:
        raise HTTPException(403, "Active workspace membership required")
    return str(role)


def _admin(role: str) -> None:
    if role not in {"owner", "admin"}:
        raise HTTPException(403, "Workspace owner or admin required")


async def _get(db: AsyncSession, workspace_id: uuid.UUID, invite_id: uuid.UUID):
    result = await db.execute(text("""
        SELECT * FROM device_setup_invitations WHERE id=:i AND workspace_id=:w FOR UPDATE
    """), {"i": invite_id, "w": workspace_id})
    row = result.mappings().first()
    if not row:
        raise HTTPException(404, "Invitation not found")
    return row


def _public(r) -> Invitation:
    return Invitation.model_validate(dict(r))


@router.get("", response_model=InvitationList)
async def list_invitations(workspace_id: uuid.UUID, db: Session, user: CurrentUser):
    role = await _membership(db, workspace_id, user.id)
    if role in {"owner", "admin"}:
        rows = (await db.execute(text("""
            SELECT * FROM device_setup_invitations
            WHERE workspace_id=:w ORDER BY created_at DESC LIMIT 250
        """), {"w": workspace_id})).mappings().all()
    else:
        rows = (await db.execute(text("""
            SELECT * FROM device_setup_invitations
            WHERE workspace_id=:w AND member_user_id=:u ORDER BY created_at DESC LIMIT 100
        """), {"w": workspace_id, "u": user.id})).mappings().all()
    return InvitationList(invitations=[_public(row) for row in rows])


@router.get("/mine", response_model=InvitationList)
async def list_my_invitations(workspace_id: uuid.UUID, db: Session, user: CurrentUser):
    """List only invitations addressed to the logged-in workspace member.

    Admin/owner access to the normal list route remains unchanged.
    """
    await _membership(db, workspace_id, user.id)
    rows = (await db.execute(text("""
        SELECT * FROM device_setup_invitations
        WHERE workspace_id=:w AND member_user_id=:u
        ORDER BY created_at DESC LIMIT 100
    """), {"w": workspace_id, "u": user.id})).mappings().all()
    return InvitationList(invitations=[_public(row) for row in rows])


@router.post("", response_model=Invitation, status_code=201)
async def create_invitation(workspace_id: uuid.UUID, payload: CreateInvitation, db: Session, user: CurrentUser):
    _admin(await _membership(db, workspace_id, user.id))
    await _membership(db, workspace_id, payload.member_user_id)
    # Capacity is rechecked at enrollment. Reserving an invitation is not enrollment.
    # Invitation/approval do not reserve a licensed slot. Capacity is enforced
    # when a fresh device is actually issued an activation code and registers.
    ident, now = uuid.uuid4(), datetime.now(timezone.utc)
    expiry = now + timedelta(days=7)
    result = await db.execute(text("""
        INSERT INTO device_setup_invitations
          (id, workspace_id, member_user_id, created_by_user_id, job_function,
           installation_method, status, created_at, expires_at)
        VALUES (:i,:w,:m,:by,:job,:method,'invited',:now,:exp)
        RETURNING *
    """), {"i": ident, "w": workspace_id, "m": payload.member_user_id,
           "by": user.id, "job": payload.job_function.strip(),
           "method": payload.installation_method, "now": now, "exp": expiry})
    row = result.mappings().one()
    await db.commit()
    return _public(row)


@router.post("/{invite_id}/accept", response_model=Invitation)
async def accept_invitation(workspace_id: uuid.UUID, invite_id: uuid.UUID, db: Session, user: CurrentUser):
    await _membership(db, workspace_id, user.id)
    row = await _get(db, workspace_id, invite_id)
    if row["member_user_id"] != user.id:
        raise HTTPException(403, "This invitation is not assigned to you")
    if row["status"] != "invited" or row["expires_at"] <= datetime.now(timezone.utc):
        raise HTTPException(409, "Invitation is not available for acceptance")
    updated = (await db.execute(text("""
        UPDATE device_setup_invitations SET status='accepted', accepted_at=now()
        WHERE id=:i RETURNING *
    """), {"i": invite_id})).mappings().one()
    await db.commit()
    return _public(updated)


@router.post("/{invite_id}/approve", response_model=Invitation)
async def approve_invitation(workspace_id: uuid.UUID, invite_id: uuid.UUID, db: Session, user: CurrentUser):
    _admin(await _membership(db, workspace_id, user.id))
    row = await _get(db, workspace_id, invite_id)
    if row["status"] != "accepted" or row["expires_at"] <= datetime.now(timezone.utc):
        raise HTTPException(409, "Only accepted, unexpired invitations may be approved")
    # Invitation/approval do not reserve a licensed slot. Capacity is enforced
    # when a fresh device is actually issued an activation code and registers.
    updated = (await db.execute(text("""
        UPDATE device_setup_invitations
        SET status='approved', approved_at=now(), approved_by_user_id=:by
        WHERE id=:i RETURNING *
    """), {"i": invite_id, "by": user.id})).mappings().one()
    await db.commit()
    return _public(updated)


@router.post("/{invite_id}/issue-code", response_model=EnrollmentSecret)
async def issue_code(workspace_id: uuid.UUID, invite_id: uuid.UUID, db: Session, user: CurrentUser):
    """Issue one code and link it to this approved invitation in ONE commit.

    Previously the generic activation service committed a half-transitioned
    invitation (code_issued with no activation_id) before the final link.
    This invitation-specific path avoids that partial state. The employee
    still owns the invitation and normal device capacity applies on new PCs.
    """
    from app.modules.devices.activation_repository import DeviceActivationRepository

    await _membership(db, workspace_id, user.id)
    row = await _get(db, workspace_id, invite_id)  # Row lock until final commit.
    now = datetime.now(timezone.utc)
    if row["member_user_id"] != user.id:
        raise HTTPException(403, "This invitation is not assigned to you")
    if row["status"] != "approved" or row["expires_at"] <= now:
        raise HTTPException(409, "Owner approval is required before enrollment")
    if row["activation_id"] is not None or row["registered_device_uuid"] is not None:
        raise HTTPException(409, "Invitation already has an enrollment attempt")
    if row["recovery_authorized_device_uuid"] is None:
        await require_device_capacity(db, workspace_id)

    expires_at = min(row["expires_at"], now + timedelta(minutes=30))
    service = DeviceActivationService(db)
    repository = DeviceActivationRepository(db)
    activation_code = service._generate_activation_code()
    try:
        activation = await repository.create_activation_code(
            workspace_id=workspace_id,
            created_by_user_id=row["created_by_user_id"],
            code_hash=service.hash_activation_code(activation_code),
            code_prefix=service._build_code_prefix(activation_code),
            status="active", is_active=True, expires_at=expires_at,
            max_uses=1, used_count=0, label=f"Invitation {invite_id}",
        )
        updated = (await db.execute(text("""
            UPDATE device_setup_invitations
            SET status='code_issued', issued_at=:issued, activation_id=:activation
            WHERE id=:invite AND workspace_id=:workspace AND status='approved'
              AND activation_id IS NULL AND registered_device_uuid IS NULL
            RETURNING id
        """), {
            "invite": invite_id, "workspace": workspace_id,
            "issued": now, "activation": activation.id,
        })).first()
        if updated is None:
            raise HTTPException(409, "Invitation changed during activation issuance")
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return EnrollmentSecret(
        activation_code=activation_code,
        expires_at=expires_at,
        instructions="Complete the approved one-click Windows Agent enrollment on this PC.",
    )


@router.post("/{invite_id}/revoke", response_model=Invitation)
async def revoke_invitation(workspace_id: uuid.UUID, invite_id: uuid.UUID, db: Session, user: CurrentUser):
    _admin(await _membership(db, workspace_id, user.id))
    row = await _get(db, workspace_id, invite_id)
    if row["registered_device_uuid"] is not None:
        raise HTTPException(409, "Computer already enrolled; revoke the actual device separately")
    if row["status"] == "code_issued":
        if row["activation_id"] is None:
            raise HTTPException(409, "Issued invitation is missing its activation")
        consumed = (await db.execute(text("""
            UPDATE device_activation_codes
            SET status='revoked', is_active=false, revoked_at=now()
            WHERE id=:a AND workspace_id=:w AND used_count=0
              AND status IN ('active', 'expired')
            RETURNING id
        """), {"a": row["activation_id"], "w": workspace_id})).first()
        if consumed is None:
            raise HTTPException(409, "Activation was used or already revoked; inspect Device Activation")
    updated = (await db.execute(text("""
        UPDATE device_setup_invitations SET status='revoked'
        WHERE id=:i AND status IN ('invited','accepted','approved','code_issued') RETURNING *
    """), {"i": invite_id})).mappings().first()
    if not updated:
        raise HTTPException(409, "Invitation cannot be revoked")
    await db.commit()
    return _public(updated)

# WORKFORCEOS_LOCAL_RETRY_V1
# This block is appended to backend/app/modules/device_onboarding/router.py.
# It does not change screen companion, screenshot, or monitoring permissions.
@router.post("/{invite_id}/retry-code", response_model=EnrollmentSecret)
async def retry_failed_enrollment_code(
    workspace_id: uuid.UUID, invite_id: uuid.UUID, db: Session, user: CurrentUser,
):
    """Explicit, bounded recovery from an UNUSED issued code after Agent failure.

    A previous code is revoked BEFORE a replacement is minted, inside one
    control-plane transaction. No code is ever revealed again from storage.
    Employee must still be the invited authenticated workspace member.
    """
    from app.modules.devices.activation_repository import DeviceActivationRepository

    await _membership(db, workspace_id, user.id)
    row = await _get(db, workspace_id, invite_id)  # FOR UPDATE
    now = datetime.now(timezone.utc)
    if row["member_user_id"] != user.id:
        raise HTTPException(403, "Invitation belongs to a different member")
    if row["status"] != "code_issued" or row["accepted_at"] is None or row["approved_at"] is None:
        raise HTTPException(409, "Only previously approved, issued invitations can be retried")
    if row["expires_at"] <= now or row["registered_device_uuid"] is not None:
        raise HTTPException(409, "Invitation expired or device already enrolled")
    if row["activation_id"] is None:
        raise HTTPException(409, "Invitation has no issued activation; contact the owner")
    if int(row["retry_count"]) >= 3:
        raise HTTPException(429, "Retry limit reached. Request a fresh owner-approved invitation")
    # Avoid invalidating credentials from a registration attempt still running.
    previous_at = row["last_retry_at"] or row["issued_at"]
    if previous_at is not None and previous_at + timedelta(seconds=90) > now:
        raise HTTPException(429, "Previous enrollment attempt may still be running. Retry after 90 seconds")
    # The old activation must be UNUSED; if consumed, never recycle/reassign it.
    old = (await db.execute(text("""
        SELECT id, used_count, status, is_active FROM device_activation_codes
        WHERE id=:a AND workspace_id=:w FOR UPDATE
    """), {"a": row["activation_id"], "w": workspace_id})).mappings().first()
    if old is None or old["used_count"] != 0:
        raise HTTPException(409, "Activation was already used or missing; inspect device registration")
    # An UNUSED expired activation is safe to replace. The activation
    # lifecycle normally sets is_active=False when marking it expired;
    # rejecting that state permanently bricks retry after 30 minutes.
    # Never resurrect a revoked, exhausted or previously consumed code.
    safe_unused = (
        (old["status"] == "active" and old["is_active"] is True)
        or old["status"] == "expired"
    )
    if not safe_unused:
        raise HTTPException(409, "Activation is revoked or unavailable; contact the owner")
    if row["recovery_authorized_device_uuid"] is None:
        await require_device_capacity(db, workspace_id)
    # NO COMMIT until invitation points at the new activation.
    await db.execute(text("""
        UPDATE device_activation_codes
        SET status='revoked', is_active=false, revoked_at=now()
        WHERE id=:a AND workspace_id=:w AND used_count=0
    """), {"a": row["activation_id"], "w": workspace_id})
    service = DeviceActivationService(db)
    repo = DeviceActivationRepository(db)
    code = service._generate_activation_code()
    expiry = min(row["expires_at"], now + timedelta(minutes=30))
    activation = await repo.create_activation_code(
        workspace_id=workspace_id, created_by_user_id=row["created_by_user_id"],
        code_hash=service.hash_activation_code(code),
        code_prefix=service._build_code_prefix(code),
        status="active", is_active=True, expires_at=expiry,
        max_uses=1, used_count=0, label=f"Invitation {invite_id} retry",
    )
    await db.execute(text("""
        UPDATE device_setup_invitations
        SET activation_id=:activation, issued_at=:issued, last_retry_at=:issued,
            retry_count=retry_count+1
        WHERE id=:i AND workspace_id=:w AND status='code_issued'
    """), {"activation": activation.id, "issued": now, "i": invite_id, "w": workspace_id})
    await db.commit()
    return EnrollmentSecret(
        activation_code=code, expires_at=expiry,
        instructions="Complete browser-to-Agent enrollment on this computer. Do not share the code.",
    )


# WORKFORCEOS_OWNER_AUTHORIZED_EXISTING_DEVICE_RECOVERY_PILOT
# The owner selects an EXISTING route for this SAME workspace/employee.
# Agent identifiers are not considered cryptographic machine proof; the
# local bridge and activation-code mechanism is controlled-pilot only.
class RecoveryCandidate(BaseModel):
    device_uuid: uuid.UUID
    hostname: str
    status: str


class RecoveryCandidateList(BaseModel):
    devices: list[RecoveryCandidate]


class AuthorizeRecoveryBody(BaseModel):
    device_uuid: uuid.UUID


async def _owner_recovery_role(db: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID):
    if await _membership(db, workspace_id, user_id) != "owner":
        raise HTTPException(403, "Workspace owner authorization required for existing-device recovery")


@router.get("/{invite_id}/recovery-candidates", response_model=RecoveryCandidateList)
async def recovery_candidates(workspace_id: uuid.UUID, invite_id: uuid.UUID, db: Session, user: CurrentUser):
    from sqlalchemy import select
    from app.modules.devices.models import Device
    from app.modules.employees.models import Employee
    from app.modules.devices.registration_service import DeviceRegistrationService
    from app.modules.devices.routing_models import DeviceRoute
    from app.db.tenant import tenant_session

    await _owner_recovery_role(db, workspace_id, user.id)
    row = await _get(db, workspace_id, invite_id)
    if row["status"] not in {"approved", "code_issued"} or row["approved_at"] is None or row["expires_at"] <= datetime.now(timezone.utc):
        raise HTTPException(409, "Only approved, unexpired invitations can request recovery")
    service = DeviceRegistrationService(db)
    await service._require_ready_workspace(workspace_id)
    registry = await service._require_ready_registry(workspace_id)
    async with tenant_session(registry.database_name, cluster_key=registry.cluster_key) as tenant:
        await service._verify_tenant_identity(tenant, workspace_id=workspace_id)
        stmt = select(Device).join(Employee, Device.employee_id == Employee.id).where(
            Employee.user_id == row["member_user_id"],
            Employee.is_active.is_(True), Employee.employment_status == "active",
            Device.is_active.is_(True), Device.status.in_(["active", "offline"]),
        )
        devices = list((await tenant.execute(stmt)).scalars())
        result = []
        for device in devices:
            route = (await db.execute(select(DeviceRoute).where(
                DeviceRoute.workspace_id == workspace_id,
                DeviceRoute.device_uuid == device.device_uuid,
                DeviceRoute.tenant_device_id == device.id,
                DeviceRoute.status == "active", DeviceRoute.is_active.is_(True),
            ))).scalar_one_or_none()
            if route is not None and device.agent_identifier:
                result.append(RecoveryCandidate(device_uuid=device.device_uuid, hostname=device.hostname, status=device.status))
        return RecoveryCandidateList(devices=result)


@router.post("/{invite_id}/authorize-recovery", response_model=Invitation)
async def authorize_existing_device_recovery(
    workspace_id: uuid.UUID, invite_id: uuid.UUID, payload: AuthorizeRecoveryBody,
    db: Session, user: CurrentUser,
):
    from sqlalchemy import select
    from app.modules.devices.models import Device
    from app.modules.employees.models import Employee
    from app.modules.devices.routing_models import DeviceRoute
    from app.modules.devices.registration_service import DeviceRegistrationService
    from app.db.tenant import tenant_session

    await _owner_recovery_role(db, workspace_id, user.id)
    row = await _get(db, workspace_id, invite_id)  # Invitation lock.
    now = datetime.now(timezone.utc)
    if row["status"] not in {"approved", "code_issued"} or row["accepted_at"] is None or row["approved_at"] is None or row["expires_at"] <= now:
        raise HTTPException(409, "A valid accepted and owner-approved invitation is required")
    if row["registered_device_uuid"] is not None or row["enrolled_at"] is not None:
        raise HTTPException(409, "An enrollment or recovery already began for this invitation")
    if row["recovery_authorized_device_uuid"] not in (None, payload.device_uuid):
        raise HTTPException(409, "This invitation is already authorized for another device")
    if row["status"] == "code_issued":
        if row["activation_id"] is None:
            raise HTTPException(409, "This invitation has no activation")
        used = (await db.execute(text("""
            SELECT used_count FROM device_activation_codes
            WHERE id=:a AND workspace_id=:w FOR UPDATE
        """), {"a": row["activation_id"], "w": workspace_id})).scalar_one_or_none()
        if used is None or used != 0:
            raise HTTPException(409, "Existing activation has been used. Request a fresh invitation")

    service = DeviceRegistrationService(db)
    await service._require_ready_workspace(workspace_id)
    registry = await service._require_ready_registry(workspace_id)
    route = (await db.execute(select(DeviceRoute).where(
        DeviceRoute.device_uuid == payload.device_uuid,
        DeviceRoute.workspace_id == workspace_id,
        DeviceRoute.status == "active", DeviceRoute.is_active.is_(True),
    ).with_for_update())).scalar_one_or_none()
    if route is None:
        raise HTTPException(409, "Device does not have an active route in this workspace")
    async with tenant_session(registry.database_name, cluster_key=registry.cluster_key) as tenant:
        await service._verify_tenant_identity(tenant, workspace_id=workspace_id)
        device = (await tenant.execute(select(Device).where(
            Device.id == route.tenant_device_id, Device.device_uuid == payload.device_uuid,
        ))).scalar_one_or_none()
        if device is None or not device.is_active or device.status not in {"active", "offline"} or not device.agent_identifier:
            raise HTTPException(409, "Device is not eligible for credential recovery")
        employee = (await tenant.execute(select(Employee).where(
            Employee.id == device.employee_id,
            Employee.user_id == row["member_user_id"],
            Employee.is_active.is_(True), Employee.employment_status == "active",
        ))).scalar_one_or_none()
        if employee is None:
            raise HTTPException(409, "Device is not assigned to the invitation's existing employee")

    # No overlapping authorized/pending recovery for the same physical record.
    duplicate = (await db.execute(text("""
        SELECT id FROM device_setup_invitations
        WHERE workspace_id=:w AND recovery_authorized_device_uuid=:d AND id<>:i
          AND recovery_confirmed_at IS NULL AND status='code_issued'
          AND (recovery_pending_expires_at > now() OR
              (recovery_pending_expires_at IS NULL AND recovery_authorized_at > now() - interval '30 minutes'))
        LIMIT 1
    """), {"w": workspace_id, "d": payload.device_uuid, "i": invite_id})).first()
    if duplicate:
        raise HTTPException(409, "A previous owner-authorized recovery is still in progress")
    await db.execute(text("""
        UPDATE device_setup_invitations
        SET recovery_authorized_device_uuid=:d, recovery_authorized_at=:now,
            recovery_authorized_by_user_id=:actor
        WHERE id=:i AND workspace_id=:w
    """), {"d": payload.device_uuid, "now": now, "actor": user.id, "i": invite_id, "w": workspace_id})
    await db.execute(text("""
        INSERT INTO device_enrollment_recovery_events
          (id,workspace_id,invitation_id,device_uuid,actor_user_id,event_type)
        VALUES (:id,:w,:i,:d,:actor,'authorized')
    """), {"id": uuid.uuid4(), "w": workspace_id, "i": invite_id, "d": payload.device_uuid, "actor": user.id})
    updated = await _get(db, workspace_id, invite_id)
    await db.commit()
    return _public(updated)


@router.post("/{invite_id}/cancel-recovery", response_model=Invitation)
async def cancel_pending_recovery(
    workspace_id: uuid.UUID, invite_id: uuid.UUID, db: Session, user: CurrentUser,
):
    """Owner cancellation revokes ONLY the pending replacement, never old secrets.

    A partially completed control commit is retryable: tenant credential may
    already be revoked. Confirmed recoveries require ordinary device controls.
    """
    from sqlalchemy import select
    from app.modules.devices.credential_models import DeviceCredential
    from app.modules.devices.routing_models import DeviceRoute
    from app.modules.devices.registration_service import DeviceRegistrationService
    from app.db.tenant import tenant_session

    await _owner_recovery_role(db, workspace_id, user.id)
    row = await _get(db, workspace_id, invite_id)
    if row["recovery_credential_id"] is None or row["registered_device_uuid"] is None or row["recovery_confirmed_at"] is not None or row["enrolled_at"] is not None or row["status"] != "code_issued":
        raise HTTPException(409, "Only a pending, unconfirmed recovery can be cancelled")
    route = (await db.execute(select(DeviceRoute).where(
        DeviceRoute.workspace_id == workspace_id,
        DeviceRoute.device_uuid == row["registered_device_uuid"],
        DeviceRoute.tenant_device_id == row["tenant_device_id"],
        DeviceRoute.status == "active", DeviceRoute.is_active.is_(True),
    ))).scalar_one_or_none()
    if route is None:
        raise HTTPException(409, "Existing recovery route is unavailable")
    service = DeviceRegistrationService(db)
    registry = await service._require_ready_registry(workspace_id)
    async with tenant_session(registry.database_name, cluster_key=registry.cluster_key) as tenant:
        await service._verify_tenant_identity(tenant, workspace_id=workspace_id)
        credential = (await tenant.execute(select(DeviceCredential).where(
            DeviceCredential.id == row["recovery_credential_id"],
            DeviceCredential.device_id == row["tenant_device_id"],
        ).with_for_update())).scalar_one_or_none()
        if credential is None:
            raise HTTPException(409, "Recovery credential record is unavailable")
        if credential.is_active:
            credential.is_active = False
            credential.status = "revoked"
            credential.revoked_at = datetime.now(timezone.utc)
            await tenant.commit()
    updated = (await db.execute(text("""
        UPDATE device_setup_invitations SET status='revoked'
        WHERE id=:i AND workspace_id=:w AND recovery_confirmed_at IS NULL
        RETURNING *
    """), {"i": invite_id, "w": workspace_id})).mappings().first()
    if not updated:
        raise HTTPException(409, "Recovery is no longer cancellable")
    await db.execute(text("""
        INSERT INTO device_enrollment_recovery_events
          (id,workspace_id,invitation_id,device_uuid,actor_user_id,event_type)
        VALUES (:id,:w,:i,:d,:actor,'cancelled')
    """), {"id": uuid.uuid4(), "w": workspace_id,
            "i": invite_id, "d": row["registered_device_uuid"], "actor": user.id})
    await db.commit()
    return _public(updated)
