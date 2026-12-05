from __future__ import annotations

import uuid
import logging
from datetime import datetime, timezone, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    ConflictError,
    ResourceNotFound,
    ValidationError,
)
from app.db.tenant import (
    tenant_session,
    validate_tenant_cluster_key,
    validate_tenant_database_name,
)
from app.db.tenant_initialization import (
    CURRENT_TENANT_SCHEMA_VERSION,
)
from app.db.tenant_models import TenantMetadata
from app.modules.devices.activation_service import (
    DeviceActivationService,
)
from app.modules.device_onboarding.registration_binding import (
    find_invitation_for_activation,
    ensure_invited_employee,
    attach_registered_device,
)
from app.modules.devices.credential_schemas import (
    DeviceRegistrationCredential,
)
from app.modules.devices.credential_service import (
    DeviceCredentialService,
)
from app.modules.devices.models import (
    DEVICE_STATUS_ACTIVE,
    Device,
)
from app.modules.devices.repository import (
    DeviceRepository,
)
from app.modules.devices.routing_service import (
    DeviceRoutingService,
)
from app.modules.devices.schemas import (
    DevicePublic,
    DeviceRegistrationRequest,
    DeviceRegistrationResponse,
)
from app.modules.employees.models import Employee
from app.modules.devices.credential_models import DeviceCredential
from app.modules.devices.credential_schemas import DeviceAuthenticationRequest
from app.modules.devices.service import (
    DeviceService,
)
from app.modules.workspaces.models import (
    TENANT_STATUS_READY,
    TenantDatabaseRegistry,
    Workspace,
)


# =========================================================
# CONSTANTS
# =========================================================

WORKSPACE_READY_STATUS = "ready"
_RECOVERY_LOG = logging.getLogger("workforceos.device_recovery")


# =========================================================
# REGISTRATION SERVICE
# =========================================================


class DeviceRegistrationService:
    """
    Complete cross-plane endpoint enrollment orchestrator.

    Enrollment flow:

        activation_code
            ↓
        control-plane activation lookup
            ↓
        trusted workspace_id
            ↓
        trusted TenantDatabaseRegistry
            ↓
        physical tenant identity verification
            ↓
        tenant Device
            ↓
        tenant DeviceCredential
            ↓
        control DeviceRoute
            ↓
        consume activation-code use
            ↓
        return device_uuid + device_secret once

    The endpoint agent never supplies:

        workspace_id
        tenant database name
        database URL
        cluster key
        trusted device_uuid
    """

    def __init__(
        self,
        control_session: AsyncSession,
    ) -> None:
        self.control_session = (
            control_session
        )

        self.activation_service = (
            DeviceActivationService(
                control_session
            )
        )

        self.routing_service = (
            DeviceRoutingService(
                control_session
            )
        )

    # =====================================================
    # TIME
    # =====================================================

    @staticmethod
    def _now() -> datetime:
        return datetime.now(
            timezone.utc
        )

    # =====================================================
    # WORKSPACE
    # =====================================================

    async def _require_ready_workspace(
        self,
        workspace_id: uuid.UUID,
    ) -> Workspace:
        result = (
            await self.control_session.execute(
                select(
                    Workspace
                ).where(
                    Workspace.id
                    == workspace_id
                )
            )
        )

        workspace = (
            result.scalar_one_or_none()
        )

        if workspace is None:
            raise ResourceNotFound(
                "Device registration target is unavailable."
            )

        if (
            workspace.status
            != WORKSPACE_READY_STATUS
        ):
            raise ValidationError(
                "Workspace is not ready "
                "for device registration."
            )

        if not workspace.is_active:
            raise ValidationError(
                "Workspace is not active."
            )

        return workspace

    # =====================================================
    # TENANT REGISTRY
    # =====================================================

    async def _require_ready_registry(
        self,
        workspace_id: uuid.UUID,
    ) -> TenantDatabaseRegistry:
        result = (
            await self.control_session.execute(
                select(
                    TenantDatabaseRegistry
                ).where(
                    TenantDatabaseRegistry.workspace_id
                    == workspace_id
                )
            )
        )

        registry = (
            result.scalar_one_or_none()
        )

        if registry is None:
            raise ResourceNotFound(
                "Device registration target is unavailable."
            )

        if (
            registry.status
            != TENANT_STATUS_READY
        ):
            raise ValidationError(
                "Workspace tenant is not ready "
                "for device registration."
            )

        validate_tenant_database_name(
            registry.database_name
        )

        validate_tenant_cluster_key(
            registry.cluster_key
        )

        return registry

    # =====================================================
    # TENANT IDENTITY
    # =====================================================

    @staticmethod
    async def _verify_tenant_identity(
        tenant_db_session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
    ) -> TenantMetadata:
        """
        Verify the physical tenant database actually belongs to
        the workspace resolved from the activation code.
        """

        result = (
            await tenant_db_session.execute(
                select(
                    TenantMetadata
                )
            )
        )

        metadata_rows = list(
            result.scalars().all()
        )

        if len(metadata_rows) != 1:
            raise ValidationError(
                "Tenant database identity "
                "verification failed."
            )

        metadata = metadata_rows[0]

        if (
            metadata.workspace_id
            != workspace_id
        ):
            raise ValidationError(
                "Tenant database workspace identity "
                "verification failed."
            )

        if not metadata.is_active:
            raise ValidationError(
                "Tenant database is inactive."
            )

        if (
            metadata.schema_version
            != CURRENT_TENANT_SCHEMA_VERSION
        ):
            raise ValidationError(
                "Tenant database schema is not current."
            )

        return metadata

    # =====================================================
    # TENANT DEVICE CREATION
    # =====================================================

    async def _create_device(
        self,
        tenant_db_session: AsyncSession,
        payload: DeviceRegistrationRequest,
        employee_id: uuid.UUID | None = None,
    ):
        repository = DeviceRepository(
            tenant_db_session
        )

        if payload.agent_identifier is not None:
            existing = (
                await repository.get_device_by_agent_identifier(
                    payload.agent_identifier
                )
            )

            if existing is not None:
                raise ConflictError(
                    "A device with this agent identifier "
                    "is already registered."
                )

        now = self._now()

        device_uuid = uuid.uuid4()

        try:
            device = (
                await repository.create_device(
                    device_uuid=device_uuid,
                    employee_id=employee_id,
                    hostname=payload.hostname,
                    os_name=payload.os_name,
                    os_version=payload.os_version,
                    architecture=payload.architecture,
                    agent_version=payload.agent_version,
                    agent_identifier=payload.agent_identifier,
                    status=DEVICE_STATUS_ACTIVE,
                    is_active=True,
                    first_seen_at=now,
                    last_seen_at=now,
                    registered_at=now,
                    monitoring_profile_id=None,
                )
            )

            await tenant_db_session.commit()

            await tenant_db_session.refresh(
                device
            )

            return device

        except IntegrityError as exc:
            await tenant_db_session.rollback()

            raise ConflictError(
                "Device registration conflicts with "
                "an existing device."
            ) from exc

    # =====================================================
    # TENANT COMPENSATION
    # =====================================================

    @staticmethod
    async def _revoke_tenant_registration(
        tenant_db_session: AsyncSession,
        *,
        device_id: uuid.UUID,
    ) -> None:
        """
        Best-effort compensation when a later control-plane step
        fails after tenant-side registration has already committed.
        """

        credential_service = (
            DeviceCredentialService(
                tenant_db_session
            )
        )

        device_service = (
            DeviceService(
                tenant_db_session
            )
        )

        try:
            await credential_service.revoke_all_device_credentials(
                device_id=device_id
            )
        except Exception:
            pass

        try:
            await device_service.revoke_device(
                device_id=device_id
            )
        except Exception:
            pass

    # =====================================================
    # REGISTER DEVICE
    # =====================================================

    async def register_device(
        self,
        payload: DeviceRegistrationRequest,
    ) -> DeviceRegistrationResponse:
        from app.core.database import control_transaction
        from app.modules.auth.models import User
        from app.modules.billing.workspace_billing import (
            require_device_capacity,
            workspace_account,
        )

        activation = await self.activation_service.resolve_activation_code(
            payload.activation_code
        )

        # A separate control transaction holds the account lock while the
        # existing enrollment flow commits its tenant/control records.
        async with control_transaction() as billing_db:
            owner_id = await workspace_account(billing_db, activation.workspace_id)
            await billing_db.execute(
                select(User.id).where(User.id == owner_id).with_for_update()
            )
            invitation = await find_invitation_for_activation(
                self.control_session,
                workspace_id=activation.workspace_id,
                activation_id=activation.activation_id,
            )
            if invitation is None or invitation.recovery_device_uuid is None:
                await require_device_capacity(billing_db, activation.workspace_id)
            return await self._register_device_with_capacity(payload)

    async def _register_device_with_capacity(
        self,
        payload: DeviceRegistrationRequest,
    ) -> DeviceRegistrationResponse:
        """
        Complete first-time endpoint enrollment.
        """

        # -------------------------------------------------
        # 1. Resolve activation code
        # -------------------------------------------------

        resolved_activation = (
            await self.activation_service.resolve_activation_code(
                payload.activation_code
            )
        )

        workspace_id = (
            resolved_activation.workspace_id
        )

        pending_invitation = await find_invitation_for_activation(
            self.control_session,
            workspace_id=workspace_id,
            activation_id=resolved_activation.activation_id,
        )

        # -------------------------------------------------
        # 2. Validate workspace
        # -------------------------------------------------

        await self._require_ready_workspace(
            workspace_id
        )

        # -------------------------------------------------
        # 3. Resolve trusted tenant
        # -------------------------------------------------

        registry = (
            await self._require_ready_registry(
                workspace_id
            )
        )

        trusted_database_name = (
            validate_tenant_database_name(
                registry.database_name
            )
        )

        trusted_cluster_key = (
            validate_tenant_cluster_key(
                registry.cluster_key
            )
        )

        # -------------------------------------------------
        # 4. Open trusted tenant DB
        # -------------------------------------------------

        async with tenant_session(
            trusted_database_name,
            cluster_key=trusted_cluster_key,
        ) as tenant_db_session:

            # ---------------------------------------------
            # 5. Verify physical tenant identity
            # ---------------------------------------------

            await self._verify_tenant_identity(
                tenant_db_session,
                workspace_id=workspace_id,
            )

            if pending_invitation is not None and pending_invitation.recovery_device_uuid is not None:
                return await self._recover_existing_device(
                    tenant_db_session, pending_invitation, payload,
                    workspace_id=workspace_id,
                    activation_id=resolved_activation.activation_id,
                    trusted_database_name=trusted_database_name,
                    trusted_cluster_key=trusted_cluster_key,
                )

            employee_id = await ensure_invited_employee(
                tenant_db_session, pending_invitation,
            )

            # ---------------------------------------------
            # 6. Create Device
            # ---------------------------------------------

            device = await self._create_device(
                tenant_db_session,
                payload,
                employee_id=employee_id,
            )

            # ---------------------------------------------
            # 7. Issue initial device credential
            # ---------------------------------------------

            credential_service = (
                DeviceCredentialService(
                    tenant_db_session
                )
            )

            try:
                issued_credential = (
                    await credential_service.issue_initial_credential(
                        device_id=device.id
                    )
                )

            except Exception:
                await self._revoke_tenant_registration(
                    tenant_db_session,
                    device_id=device.id,
                )

                raise

            # ---------------------------------------------
            # 8. Create global device route
            # ---------------------------------------------

            try:
                await self.routing_service.create_route(
                    workspace_id=workspace_id,
                    device_uuid=device.device_uuid,
                    tenant_device_id=device.id,
                )

            except Exception:
                await self._revoke_tenant_registration(
                    tenant_db_session,
                    device_id=device.id,
                )

                raise

            # ---------------------------------------------
            # 9. Consume activation code
            # ---------------------------------------------

            try:
                await attach_registered_device(
                    self.control_session,
                    invitation=pending_invitation,
                    device_uuid=device.device_uuid,
                    tenant_device_id=device.id,
                    employee_id=employee_id,
                )
                await self.activation_service.consume_activation_code(
                    activation_id=(
                        resolved_activation.activation_id
                    ),
                    workspace_id=workspace_id,
                )

            except Exception:
                # Revoke the control route first.

                try:
                    await self.routing_service.revoke_route(
                        device_uuid=device.device_uuid
                    )
                except Exception:
                    pass

                # Then revoke tenant credential/device.

                await self._revoke_tenant_registration(
                    tenant_db_session,
                    device_id=device.id,
                )

                raise

            # ---------------------------------------------
            # 10. Return one-time credential
            # ---------------------------------------------

            return DeviceRegistrationResponse(
                message="Device registered.",
                device=DevicePublic.model_validate(
                    device
                ),
                credential=DeviceRegistrationCredential(
                    device_uuid=device.device_uuid,
                    device_secret=(
                        issued_credential.device_secret
                    ),
                ),
            )


    # =====================================================
    # CONTROL-PLANE RECOVERY: ONE ATOMIC COMMIT
    # =====================================================

    async def _write_recovery_control_rows(
        self, *, invitation_id: uuid.UUID, workspace_id: uuid.UUID,
        activation_id: uuid.UUID, device_uuid: uuid.UUID,
        tenant_device_id: uuid.UUID, employee_id: uuid.UUID,
        credential_id: uuid.UUID, pending_expires_at: datetime,
        phase: str,
    ) -> None:
        """Write invitation + audit + activation within the CALLER'S transaction.

        Crucially, this method NEVER commits, refreshes or rolls back.
        All three statements succeed together or are rolled back together.
        It is also used inside a rolled-back SAVEPOINT before a tenant
        credential is minted, to catch deterministic control SQL failures.
        """
        stage = "control_invitation_link"
        try:
            result = await self.control_session.execute(text("""
                UPDATE device_setup_invitations
                SET registered_device_uuid=:d, tenant_device_id=:td,
                    registered_employee_id=:e, recovery_credential_id=:cred,
                    recovery_pending_expires_at=:exp
                WHERE id=:i AND workspace_id=:w AND status='code_issued'
                  AND registered_device_uuid IS NULL
                  AND recovery_credential_id IS NULL
                  AND recovery_authorized_device_uuid=:d
                  AND recovery_authorized_at > now() - interval '30 minutes'
            """), {
                "d": device_uuid, "td": tenant_device_id,
                "e": employee_id, "cred": credential_id,
                "exp": pending_expires_at, "i": invitation_id,
                "w": workspace_id,
            })
            if result.rowcount != 1:
                raise ConflictError("Recovery authorization or invitation changed")

            stage = "control_audit_event"
            await self.control_session.execute(text("""
                INSERT INTO device_enrollment_recovery_events
                  (id, workspace_id, invitation_id, device_uuid, event_type)
                VALUES (:id, :w, :i, :d, 'credential_issued')
            """), {
                "id": uuid.uuid4(), "w": workspace_id,
                "i": invitation_id, "d": device_uuid,
            })

            stage = "control_activation_consume"
            # The generic activation service commits and refreshes itself.
            # Calling it here can introduce a hidden transaction boundary.
            # This conditional UPDATE preserves one-use, expiry and quota
            # guarantees while keeping the whole recovery in one commit.
            used = await self.control_session.execute(text("""
                UPDATE device_activation_codes
                SET used_count = used_count + 1,
                    last_used_at = now(),
                    status = CASE
                      WHEN max_uses IS NOT NULL
                           AND used_count + 1 >= max_uses
                      THEN 'exhausted' ELSE 'active' END,
                    is_active = CASE
                      WHEN max_uses IS NOT NULL
                           AND used_count + 1 >= max_uses
                      THEN false ELSE true END
                WHERE id=:activation AND workspace_id=:workspace
                  AND status='active' AND is_active=true
                  AND used_count=0
                  AND (expires_at IS NULL OR expires_at > now())
                  AND (max_uses IS NULL OR used_count < max_uses)
                RETURNING id
            """), {
                "activation": activation_id, "workspace": workspace_id,
            })
            if used.scalar_one_or_none() is None:
                raise ConflictError("Recovery activation is no longer usable")
        except Exception as exc:
            _RECOVERY_LOG.error(
                "recovery_stage_failed phase=%s stage=%s exception=%s "
                "sqlstate=%s invitation=%s",
                phase, stage, type(exc).__name__,
                getattr(getattr(exc, "orig", None), "sqlstate", None) or "none",
                invitation_id,
            )
            raise

    # =====================================================
    # OWNER-APPROVED SAME-DEVICE RECOVERY (PILOT ONLY)
    # =====================================================

    async def _recover_existing_device(
        self, tenant: AsyncSession, invitation, payload: DeviceRegistrationRequest,
        *, workspace_id: uuid.UUID, activation_id: uuid.UUID,
        trusted_database_name: str, trusted_cluster_key: str,
    ) -> DeviceRegistrationResponse:
        from app.modules.devices.routing_models import DeviceRoute

        now = self._now()
        if not invitation.recovery_authorized_at or invitation.recovery_authorized_at < now - timedelta(minutes=30):
            _RECOVERY_LOG.warning("recovery_preflight_rejected check=authorization_expired")
            raise ValidationError("Owner's device-recovery authorization expired")
        if not payload.agent_identifier:
            _RECOVERY_LOG.warning("recovery_preflight_rejected check=agent_identity_missing")
            raise ValidationError("This recovery requires an existing Agent identity")
        # Only the already-linked employee. Do NOT auto-create or relink.
        employee = (await tenant.execute(select(Employee).where(
            Employee.user_id == invitation.user_id,
            Employee.is_active.is_(True), Employee.employment_status == "active",
        ))).scalar_one_or_none()
        device = (await tenant.execute(select(Device).where(
            Device.device_uuid == invitation.recovery_device_uuid,
        ).with_for_update())).scalar_one_or_none()
        if employee is None or device is None or device.employee_id != employee.id or not device.is_active or device.status not in {"active", "offline"}:
            _RECOVERY_LOG.warning("recovery_preflight_rejected check=employee_device_link_invalid")
            raise ConflictError("Device recovery requires the same active employee/device assignment")
        if device.agent_identifier != payload.agent_identifier:
            _RECOVERY_LOG.warning("recovery_preflight_rejected check=agent_identifier_mismatch")
            raise ConflictError("The installed Agent identity does not match the owner-authorized device")
        route = (await self.control_session.execute(select(DeviceRoute).where(
            DeviceRoute.device_uuid == device.device_uuid,
            DeviceRoute.tenant_device_id == device.id,
            DeviceRoute.workspace_id == workspace_id,
            DeviceRoute.status == "active", DeviceRoute.is_active.is_(True),
        ))).scalar_one_or_none()
        if route is None:
            _RECOVERY_LOG.warning("recovery_preflight_rejected check=trusted_route_mismatch")
            raise ConflictError("Existing device route does not match the workspace")
        active_other = (await self.control_session.execute(text("""
            SELECT id FROM device_setup_invitations
            WHERE workspace_id=:w AND recovery_authorized_device_uuid=:d AND id<>:i
              AND recovery_confirmed_at IS NULL AND status='code_issued'
              AND (recovery_pending_expires_at > now() OR
                   (recovery_pending_expires_at IS NULL AND recovery_authorized_at > now() - interval '30 minutes'))
            LIMIT 1
        """), {"w": workspace_id, "d": device.device_uuid, "i": invitation.id})).first()
        if active_other:
            _RECOVERY_LOG.warning("recovery_preflight_rejected check=another_recovery_active")
            raise ConflictError("Another recovery is in progress for this device")

        # PRE-FLIGHT: validate every known control-plane uniqueness/activation
        # constraint BEFORE committing anything in the tenant database.
        # The invitation row is already locked by find_invitation_for_activation.
        # This cannot guarantee two-DB atomicity; the compensation below handles
        # failures between commits without ever revoking an original credential.
        stage = "control_preflight"
        existing_link = (await self.control_session.execute(text("""
            SELECT id FROM device_setup_invitations
            WHERE registered_device_uuid=:device_uuid AND id<>:invitation_id
            LIMIT 1
        """), {"device_uuid": device.device_uuid,
                "invitation_id": invitation.id})).first()
        if existing_link is not None:
            _RECOVERY_LOG.warning("recovery_preflight_rejected check=previous_enrollment_link")
            raise ConflictError(
                "The existing computer already belongs to another enrollment record. "
                "Owner review is required before recovery."
            )

        activation_row = (await self.control_session.execute(text("""
            SELECT used_count, status, is_active, expires_at
            FROM device_activation_codes
            WHERE id=:activation AND workspace_id=:workspace
            FOR UPDATE
        """), {"activation": activation_id, "workspace": workspace_id})).mappings().first()
        if (activation_row is None or activation_row["used_count"] != 0
                or activation_row["status"] != "active"
                or not activation_row["is_active"]
                or (activation_row["expires_at"] is not None
                    and activation_row["expires_at"] <= now)):
            _RECOVERY_LOG.warning("recovery_preflight_rejected check=activation_not_usable")
            raise ConflictError("A fresh unused and unexpired activation is required")

        # Trial the EXACT control DML under a PostgreSQL SAVEPOINT. The nested
        # transaction is always rolled back; no invitation/code/audit change is
        # durable. This catches FK, CHECK, UNIQUE, trigger and column errors
        # BEFORE the tenant DB gets a new staged credential.
        # It runs only for an explicit, currently owner-authorized recovery.
        try:
            async with self.control_session.begin_nested() as trial:
                await self._write_recovery_control_rows(
                    invitation_id=invitation.id, workspace_id=workspace_id,
                    activation_id=activation_id, device_uuid=device.device_uuid,
                    tenant_device_id=device.id, employee_id=employee.id,
                    credential_id=uuid.uuid4(),
                    pending_expires_at=now + timedelta(minutes=20),
                    phase="preflight_savepoint",
                )
                await trial.rollback()
            _RECOVERY_LOG.info(
                "recovery_control_preflight_passed invitation=%s", invitation.id
            )
        except Exception:
            # Savepoint context rolls back even on PostgreSQL constraint error.
            # No tenant credential has been issued yet.
            raise

        # Stage the replacement in the existing tenant. Version 1 stays valid.
        # The staged secret has a short TTL and is returned only on success.
        # Reconcile only stale, UNCONFIRMED, expired replacement credentials.
        # V1 (no expiration) is never a candidate. This is performed inside
        # the next tenant staging transaction and is safe to repeat.
        from app.modules.devices.credential_models import (
            DEVICE_CREDENTIAL_STATUS_EXPIRED,
        )
        stage = "tenant_expired_credential_reconcile"
        try:
            stale = await tenant.execute(update(DeviceCredential).where(
                DeviceCredential.device_id == device.id,
                DeviceCredential.version > 1,
                DeviceCredential.status == "active",
                DeviceCredential.is_active.is_(True),
                DeviceCredential.expires_at.is_not(None),
                DeviceCredential.expires_at < now,
                DeviceCredential.last_used_at.is_(None),
            ).values(status=DEVICE_CREDENTIAL_STATUS_EXPIRED, is_active=False))
            if stale.rowcount:
                _RECOVERY_LOG.info(
                    "recovery_expired_staged_reconciled count=%s device=%s",
                    stale.rowcount, device.device_uuid,
                )
            stage = "tenant_credential_issue"
            credential_service = DeviceCredentialService(tenant)
            expiry = now + timedelta(minutes=20)
            issued = await credential_service.issue_staged_recovery_credential(
                device_id=device.id, expires_at=expiry,
            )
        except Exception as exc:
            _RECOVERY_LOG.error(
                "recovery_stage_failed stage=%s exception=%s sqlstate=%s "
                "invitation=%s device=%s",
                stage, type(exc).__name__,
                getattr(getattr(exc, "orig", None), "sqlstate", None) or "none",
                invitation.id, device.device_uuid,
            )
            raise
        stage = "control_committing"
        try:
            await self._write_recovery_control_rows(
                invitation_id=invitation.id, workspace_id=workspace_id,
                activation_id=activation_id, device_uuid=device.device_uuid,
                tenant_device_id=device.id, employee_id=employee.id,
                credential_id=issued.credential.id, pending_expires_at=expiry,
                phase="finalize",
            )
            # One explicit durable commit for link, audit and code use.
            await self.control_session.commit()
        except Exception as exc:
            # Never log an activation code, plaintext device secret, SQL
            # bound values or HTTP request body. SQLSTATE identifies a failed
            # database constraint without disclosing credentials.
            sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
            _RECOVERY_LOG.error(
                "recovery_stage_failed stage=%s exception=%s sqlstate=%s "
                "invitation=%s device=%s",
                stage, type(exc).__name__, sqlstate or "none",
                invitation.id, device.device_uuid,
            )
            await self.control_session.rollback()

            # Crucial: consume_activation_code() can COMMIT and then throw
            # during refresh. Check durable control state BEFORE revoking the
            # newly-issued tenant credential; otherwise an already-committed
            # recovery would be broken by our compensator.
            durable_link = None
            durable_read_ok = False
            try:
                durable_link = (await self.control_session.execute(text("""
                    SELECT recovery_credential_id FROM device_setup_invitations
                    WHERE id=:invitation AND workspace_id=:workspace
                """), {"invitation": invitation.id,
                        "workspace": workspace_id})).scalar_one_or_none()
                durable_read_ok = True
            except Exception as verification_error:
                _RECOVERY_LOG.error(
                    "recovery_durable_state_unavailable exception=%s "
                    "invitation=%s",
                    type(verification_error).__name__, invitation.id,
                )
                await self.control_session.rollback()

            if durable_read_ok and durable_link != issued.credential.id:
                # A new independent tenant transaction prevents a failed
                # control session from poisoning cleanup. Guard by exact
                # credential+device+expiry: V1 and other devices cannot match.
                try:
                    async with tenant_session(
                        trusted_database_name, cluster_key=trusted_cluster_key,
                    ) as cleanup:
                        result = await cleanup.execute(update(DeviceCredential).where(
                            DeviceCredential.id == issued.credential.id,
                            DeviceCredential.device_id == device.id,
                            DeviceCredential.expires_at.is_not(None),
                            DeviceCredential.is_active.is_(True),
                        ).values(
                            status="revoked", is_active=False,
                            revoked_at=self._now(),
                        ))
                        await cleanup.commit()
                        _RECOVERY_LOG.warning(
                            "recovery_staged_credential_compensated "
                            "credential_version=%s changed_rows=%s invitation=%s",
                            issued.credential.version, result.rowcount,
                            invitation.id,
                        )
                except Exception as cleanup_error:
                    _RECOVERY_LOG.error(
                        "recovery_compensation_failed exception=%s "
                        "invitation=%s; replacement will expire at TTL",
                        type(cleanup_error).__name__, invitation.id,
                    )
            else:
                # Unknown durable state: do NOT revoke. TTL bounds exposure.
                # If link committed, Agent confirmation/cancellation can resume.
                _RECOVERY_LOG.warning(
                    "recovery_compensation_skipped durable_linked=%s "
                    "state_verified=%s invitation=%s",
                    durable_link == issued.credential.id,
                    durable_read_ok, invitation.id,
                )
            raise

        _RECOVERY_LOG.info(
            "recovery_staged_control_committed invitation=%s device=%s "
            "credential_version=%s",
            invitation.id, device.device_uuid, issued.credential.version,
        )

        return DeviceRegistrationResponse(
            message="Existing device recovery awaiting Agent confirmation.",
            device=DevicePublic.model_validate(device),
            credential=DeviceRegistrationCredential(
                device_uuid=device.device_uuid, device_secret=issued.device_secret,
            ),
            recovery_confirmation_required=True,
        )

    async def confirm_recovery(self, payload: DeviceAuthenticationRequest) -> bool:
        """Only the exact freshly-issued secret can confirm local persistence.

        Stage 1 created a short-lived credential without revoking the old one.
        Stage 2 confirms possession of the new credential, revokes old active
        credentials, and records enrollment in the control plane. Safe to retry.
        """
        import hmac
        from app.modules.devices.credential_models import (
            DEVICE_CREDENTIAL_STATUS_ACTIVE, DEVICE_CREDENTIAL_STATUS_REVOKED,
        )
        route = await self.routing_service.resolve_device_route(device_uuid=payload.device_uuid)
        await self._require_ready_workspace(route.workspace_id)
        registry = await self._require_ready_registry(route.workspace_id)
        async with tenant_session(registry.database_name, cluster_key=registry.cluster_key) as tenant:
            await self._verify_tenant_identity(tenant, workspace_id=route.workspace_id)
            service = DeviceCredentialService(tenant)
            candidate_hash = service.hash_device_secret(payload.device_secret)
            # Lookup by the secret's hash and validate it against the trusted route.
            credential = (await tenant.execute(select(DeviceCredential).where(
                DeviceCredential.secret_hash == candidate_hash,
                DeviceCredential.device_id == route.tenant_device_id,
            ).with_for_update())).scalar_one_or_none()
            if credential is None or not credential.is_active or credential.status != DEVICE_CREDENTIAL_STATUS_ACTIVE:
                raise ResourceNotFound("Device recovery confirmation rejected")
            if not hmac.compare_digest(candidate_hash, credential.secret_hash):
                raise ResourceNotFound("Device recovery confirmation rejected")
            row = (await self.control_session.execute(text("""
                SELECT * FROM device_setup_invitations
                WHERE workspace_id=:w AND registered_device_uuid=:d
                  AND tenant_device_id=:td AND recovery_credential_id=:cred
                  AND status='code_issued' FOR UPDATE
            """), {"w": route.workspace_id, "d": payload.device_uuid,
                    "td": route.tenant_device_id, "cred": credential.id})).mappings().first()
            if row is None:
                raise ResourceNotFound("Device recovery confirmation rejected")
            if row["recovery_confirmed_at"] is not None:
                return True  # Idempotent after control commit.
            now = self._now()
            if row["recovery_pending_expires_at"] is None:
                raise ValidationError("Device recovery confirmation missing its authorization")
            if credential.expires_at is not None:
                # Still-staged credential, which must not be expired.
                if row["recovery_pending_expires_at"] <= now or credential.expires_at <= now:
                    raise ValidationError("Device recovery confirmation expired. Owner authorization required")
            # expires_at=None means tenant-side confirmation already succeeded,
            # but a control DB commit may have failed. We can safely complete
            # it using the same authenticated new secret (idempotent).
            # Do not change device UUID, employee, route or subscription count.
            device = (await tenant.execute(select(Device).where(
                Device.id == route.tenant_device_id, Device.device_uuid == route.device_uuid,
            ).with_for_update())).scalar_one_or_none()
            if (device is None or not device.is_active or device.status not in {"active", "offline"}
                or device.employee_id != row["registered_employee_id"]):
                raise ConflictError("Existing device identity or assignment changed")
            still_linked = (await tenant.execute(select(Employee).where(
                Employee.id == row["registered_employee_id"],
                Employee.user_id == row["member_user_id"],
                Employee.is_active.is_(True), Employee.employment_status == "active",
            ))).scalar_one_or_none()
            if still_linked is None:
                raise ConflictError("Employee login link changed during recovery")
            older = (await tenant.execute(select(DeviceCredential).where(
                DeviceCredential.device_id == device.id,
                DeviceCredential.id != credential.id,
                DeviceCredential.status == DEVICE_CREDENTIAL_STATUS_ACTIVE,
                DeviceCredential.is_active.is_(True),
            ).with_for_update())).scalars().all()
            for old in older:
                old.status = DEVICE_CREDENTIAL_STATUS_REVOKED
                old.is_active = False
                old.revoked_at = now
            credential.expires_at = None
            await tenant.commit()
            # If this control commit fails, the confirmation is idempotently
            # retryable with the same new credential. Never issue another token.
            await self.control_session.execute(text("""
                UPDATE device_setup_invitations
                SET enrolled_at=:now, recovery_confirmed_at=:now
                WHERE id=:i AND recovery_confirmed_at IS NULL
            """), {"now": now, "i": row["id"]})
            await self.control_session.execute(text("""
                INSERT INTO device_enrollment_recovery_events
                  (id,workspace_id,invitation_id,device_uuid,event_type)
                VALUES (:id,:w,:i,:d,'confirmed')
            """), {"id": uuid.uuid4(), "w": route.workspace_id,
                    "i": row["id"], "d": route.device_uuid})
            await self.control_session.commit()
            return True

# =========================================================
# PUBLIC EXPORTS
# =========================================================


__all__ = [
    "WORKSPACE_READY_STATUS",
    "DeviceRegistrationService",
]
