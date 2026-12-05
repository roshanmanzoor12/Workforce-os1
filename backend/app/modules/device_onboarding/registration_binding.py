"""Bind a one-use device activation to an approved member invitation.

The activation is resolved by the existing registration service; the agent cannot
choose an employee, workspace or tenant. No screen/monitoring permission changes.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, ValidationError
from app.modules.auth.models import User
from app.modules.employees.models import Employee


@dataclass(frozen=True)
class PendingInvitation:
    id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    job_function: str
    first_name: str
    last_name: str
    email: str
    username: str
    email_verified: bool
    recovery_device_uuid: uuid.UUID | None
    recovery_authorized_at: datetime | None


async def find_invitation_for_activation(
    control: AsyncSession, *, workspace_id: uuid.UUID, activation_id: uuid.UUID,
) -> PendingInvitation | None:
    """Lock the invitation and verify its owner-approved account binding."""
    row = (await control.execute(text("""
        SELECT id, member_user_id, job_function, expires_at, accepted_at,
               approved_at, status, registered_device_uuid,
               recovery_authorized_device_uuid, recovery_authorized_at
        FROM device_setup_invitations
        WHERE workspace_id=:w AND activation_id=:a
        FOR UPDATE
    """), {"w": workspace_id, "a": activation_id})).mappings().first()
    if row is None:
        # Explicit non-invitation activation codes preserve their previous behavior.
        return None
    if (row["status"] != "code_issued" or row["accepted_at"] is None
        or row["approved_at"] is None or row["registered_device_uuid"] is not None
        or row["expires_at"] <= datetime.now(timezone.utc)):
        raise ValidationError("Invitation is no longer valid for device registration.")

    membership = await control.scalar(text("""
        SELECT 1 FROM workspace_memberships
        WHERE workspace_id=:w AND user_id=:u AND status='active'
    """), {"w": workspace_id, "u": row["member_user_id"]})
    if membership is None:
        raise ValidationError("The invited user is not an active workspace member.")
    user = (await control.execute(select(User).where(User.id == row["member_user_id"]))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise ValidationError("The invited user account is not active.")
    return PendingInvitation(
        id=row["id"], workspace_id=workspace_id, user_id=user.id,
        job_function=row["job_function"], first_name=user.first_name or "",
        last_name=user.last_name or "", email=user.email,
        username=user.username, email_verified=bool(user.is_email_verified),
        recovery_device_uuid=row["recovery_authorized_device_uuid"],
        recovery_authorized_at=row["recovery_authorized_at"],
    )


async def ensure_invited_employee(
    tenant: AsyncSession, invitation: PendingInvitation | None,
) -> uuid.UUID | None:
    """Reuse linked HR employee; create one for invited members when absent.

    A matching unlinked work-email is never silently claimed unless the login
    address is verified. This avoids cross-account employee attribution.
    """
    if invitation is None:
        return None
    existing = (await tenant.execute(select(Employee).where(
        Employee.user_id == invitation.user_id
    ))).scalar_one_or_none()
    if existing is not None:
        if not existing.is_active or existing.employment_status != "active":
            raise ValidationError("Linked employee is not active; enrollment blocked.")
        return existing.id

    same_email = (await tenant.execute(select(Employee).where(
        func.lower(Employee.work_email) == invitation.email.lower()
    ))).scalar_one_or_none()
    if same_email is not None:
        if same_email.user_id is not None or not invitation.email_verified:
            raise ConflictError("An existing employee must be verified and linked by HR first.")
        if not same_email.is_active or same_email.employment_status != "active":
            raise ValidationError("Matching employee is not active.")
        same_email.user_id = invitation.user_id
        await tenant.flush()
        return same_email.id

    # Owner approval + the recipient accepting are prerequisites to this call.
    # Use full UUID to avoid collisions between auto-generated employee codes.
    new_employee = Employee(
        user_id=invitation.user_id,
        employee_code=f"WOS-{invitation.user_id.hex}",
        first_name=(invitation.first_name or invitation.username)[:100],
        last_name=(invitation.last_name or "Member")[:100],
        work_email=invitation.email,
        job_title=invitation.job_function,
        employment_status="active",
        is_active=True,
    )
    tenant.add(new_employee)
    await tenant.flush()
    return new_employee.id


async def attach_registered_device(
    control: AsyncSession, *, invitation: PendingInvitation | None,
    device_uuid: uuid.UUID, tenant_device_id: uuid.UUID,
    employee_id: uuid.UUID | None,
) -> None:
    """Stage invitation-to-device proof in the same control transaction as
    activation consumption. consume_activation_code() commits it afterward.
    """
    if invitation is None:
        return
    if employee_id is None:
        raise ValidationError("Invitation-linked device must have an employee.")
    result = await control.execute(text("""
        UPDATE device_setup_invitations
        SET registered_device_uuid=:d, tenant_device_id=:td,
            registered_employee_id=:e, enrolled_at=now()
        WHERE id=:i AND workspace_id=:w AND status='code_issued'
          AND registered_device_uuid IS NULL
    """), {"d": device_uuid, "td": tenant_device_id,
           "e": employee_id, "i": invitation.id, "w": invitation.workspace_id})
    if result.rowcount != 1:
        raise ConflictError("Invitation has already been used for another computer.")
