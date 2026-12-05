"""Account-owned optional workspace device budgets. No enrollment or credential changes."""
from datetime import datetime, timezone
from uuid import UUID
import sqlalchemy as sa
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

metadata = sa.MetaData()
allocations = sa.Table('wfos_device_allocations_v1', metadata,
    sa.Column('owner_id', sa.Uuid(), primary_key=True),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('limits', sa.JSON(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('revision >= 1', name='ck_wfos_device_allocations_v1_revision'))

class AllocationItem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    workspace_id: UUID
    limit: int = Field(strict=True, ge=0, le=1_000_000)

class AllocationInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(strict=True, ge=0)
    allocations: list[AllocationItem] = Field(max_length=1000)


def validate_allocation(request, revision, usage, account_limit):
    if request.expected_revision != revision:
        raise HTTPException(409, 'Allocation revision changed. Reload before saving.')
    result = {str(x.workspace_id): x.limit for x in request.allocations}
    if len(result) != len(request.allocations) or set(result) != set(usage):
        raise HTTPException(409, 'Specify each currently owned active workspace exactly once.')
    if account_limit is None or sum(result.values()) > account_limit:
        raise HTTPException(409, 'Allocated seats exceed the configured account allowance.')
    if any(result[k] < v for k, v in usage.items()):
        raise HTTPException(409, 'A workspace allocation cannot be lower than its registered device count.')
    return result


def enforce_allocation(limits, workspace_id, used, account_limit):
    if limits is None:  # Existing accounts retain shared capacity until owner enables allocation.
        return
    if sum(limits.values()) > account_limit:
        raise HTTPException(409, 'Workspace allocations exceed current plan. Revise allocations before enrollment.')
    if used >= limits.get(str(workspace_id), 0):
        raise HTTPException(409, 'Workspace device allocation has been reached or has not been assigned.')


async def stored_allocation(db, owner_id):
    row = (await db.execute(sa.select(allocations).where(allocations.c.owner_id == owner_id))).mappings().one_or_none()
    if row is None:
        return 0, None
    limits = row['limits']
    if not isinstance(limits, dict) or any(not isinstance(k, str) or type(v) is not int or not 0 <= v <= 1_000_000 for k,v in limits.items()):
        raise HTTPException(503, 'Workspace allocations are invalid; administrator review required.')
    return row['revision'], limits


async def allocation_state(db, owner_id):
    from .workspace_billing import count_devices_by_workspace, account_device_entitlement
    code, status, exempt, limit = await account_device_entitlement(db, owner_id)
    rows = await count_devices_by_workspace(db, owner_id)
    revision, limits = await stored_allocation(db, owner_id)
    return dict(revision=revision, allocation_enabled=limits is not None, account_limit=limit,
        billing_exempt=exempt, subscription_active=status.value in {'active','trialing'},
        reserved=sum(limits.values()) if limits is not None else None,
        workspaces=[dict(workspace_id=k, name=v['name'], registered=v['registered'],
            limit=limits.get(k, 0) if limits is not None else None) for k,v in rows.items()])


async def publish_allocation(db, owner_id, request):
    from app.modules.auth.models import User
    # Same row lock as DeviceRegistrationService.register_device. Caller owns transaction.
    owner = await db.scalar(sa.select(User.id).where(User.id == owner_id).with_for_update())
    if owner is None:
        raise HTTPException(403, 'Billing account not available.')
    state = await allocation_state(db, owner_id)
    if state['billing_exempt'] or not state['subscription_active'] or state['account_limit'] is None:
        raise HTTPException(409, 'A finite active account allowance is required.')
    usage = {x['workspace_id']: x['registered'] for x in state['workspaces']}
    limits = validate_allocation(request, state['revision'], usage, state['account_limit'])
    revision = state['revision'] + 1
    values = dict(revision=revision, limits=limits, updated_at=datetime.now(timezone.utc))
    if state['revision'] == 0:
        await db.execute(allocations.insert().values(owner_id=owner_id, **values))
    else:
        await db.execute(allocations.update().where(allocations.c.owner_id == owner_id).values(**values))
    return await allocation_state(db, owner_id)


def schema_state(connection):
    inspector = sa.inspect(connection)
    if allocations.name not in inspector.get_table_names():
        return 'missing'
    columns = {c['name']: c for c in inspector.get_columns(allocations.name)}
    if set(columns) != set(allocations.c.keys()):
        return 'conflict'
    for c in allocations.c:
        actual = columns[c.name]
        if bool(actual['nullable']) != bool(c.nullable) or str(actual['type'].compile(dialect=connection.dialect)).upper() != str(c.type.compile(dialect=connection.dialect)).upper():
            return 'conflict'
    if inspector.get_pk_constraint(allocations.name)['constrained_columns'] != ['owner_id']:
        return 'conflict'
    return 'ready' if any(c['name']=='ck_wfos_device_allocations_v1_revision' for c in inspector.get_check_constraints(allocations.name)) else 'conflict'
