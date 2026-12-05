"""Versioned, tenant-local policy review storage. No collection or capture changes."""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from uuid import UUID, uuid4
import json
from typing import Literal

import sqlalchemy as sa
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from app.modules.reports.occupation_review import Rule, OccupationReviewRequest, build_occupation_review
from app.modules.reports.permissions import require_report_scope
from app.modules.reports.schemas import ReportScope, ReportRunRequest, ReportKey
from app.modules.billing.workspace_billing import require_workspace_feature
from app.modules.workspace_permissions.permissions import WorkspacePermission as P
from app.modules.employees.models import Employee

# Separate feature-schema metadata. Installed only by the explicit offline CLI.
metadata = sa.MetaData()
policies = sa.Table('wfos_occupation_policy_v1', metadata,
    sa.Column('id', sa.Uuid(), primary_key=True),
    sa.Column('occupation_key', sa.String(450), nullable=False),
    sa.Column('occupation', sa.String(150), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('rules', sa.JSON(), nullable=False),
    sa.Column('threshold', sa.Integer(), nullable=False),
    sa.Column('published_by', sa.Uuid(), nullable=False),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=False),
    sa.UniqueConstraint('occupation_key','version',name='uq_wfos_occ_policy_v1_version'),
    sa.CheckConstraint('version >= 1 AND threshold BETWEEN 60 AND 86400', name='ck_wfos_occ_policy_v1_bounds'))
alerts = sa.Table('wfos_occupation_alert_v1', metadata,
    sa.Column('id', sa.Uuid(), primary_key=True),
    sa.Column('dedupe_key', sa.String(64), nullable=False, unique=True),
    sa.Column('policy_id', sa.Uuid(), sa.ForeignKey(policies.c.id), nullable=False),
    sa.Column('policy_hash', sa.String(64), nullable=False),
    sa.Column('employee_id', sa.Uuid(), nullable=False, index=True),
    sa.Column('start_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('end_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('kind', sa.String(16), nullable=False),
    sa.Column('name', sa.String(253), nullable=False),
    sa.Column('duration_seconds', sa.BigInteger(), nullable=False),
    sa.Column('event_count', sa.BigInteger(), nullable=False),
    sa.Column('status', sa.String(16), nullable=False),
    sa.Column('created_by', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("status IN ('open','acknowledged','resolved') AND kind IN ('application','website') AND duration_seconds >= 0 AND event_count >= 0 AND end_at > start_at", name='ck_wfos_occ_alert_v1_values'))
decisions = sa.Table('wfos_occupation_decision_v1', metadata,
    sa.Column('id', sa.Uuid(), primary_key=True),
    sa.Column('alert_id', sa.Uuid(), sa.ForeignKey(alerts.c.id), nullable=False, index=True),
    sa.Column('from_status', sa.String(16), nullable=False),
    sa.Column('to_status', sa.String(16), nullable=False),
    sa.Column('decided_by', sa.Uuid(), nullable=False),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("(from_status = 'open' AND to_status = 'acknowledged') OR (from_status = 'acknowledged' AND to_status = 'resolved')", name='ck_wfos_occ_decision_v1_transition'))

LOCK_KEY = 72693482101  # PostgreSQL transaction lock, local to tenant DB.

def now():
    return datetime.now(timezone.utc)

def occupation_key(value):
    value=value.strip()
    if not value or len(value)>150 or len(value.casefold())>450:
        raise ValueError('Use a current occupation of at most 150 characters.')
    return value.casefold()

class PolicyInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    occupation: str=Field(min_length=1,max_length=150)
    expected_revision: UUID | None = None
    enabled: bool=True
    rules: list[Rule]=Field(min_length=1,max_length=100)
    review_threshold_seconds: int=Field(default=300,ge=60,le=86400)
    @field_validator('occupation')
    @classmethod
    def clean(cls,v):
        occupation_key(v)
        return v.strip()
    @model_validator(mode='after')
    def unique_rules(self):
        if len({(r.kind,r.name) for r in self.rules}) != len(self.rules):
            raise ValueError('Duplicate application/domain rule.')
        return self

class RunInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    employee_id: UUID
    policy_id: UUID
    start_at: datetime
    end_at: datetime
    @model_validator(mode='after')
    def valid_window(self):
        if self.start_at.utcoffset() is None or self.end_at.utcoffset() is None:
            raise ValueError('Use timezone-aware timestamps.')
        if not timedelta(0)<self.end_at-self.start_at<=timedelta(days=31) or self.end_at>now():
            raise ValueError('Choose a completed range of at most 31 days.')
        return self

class DecisionInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    employee_id: UUID
    expected_status: Literal['open','acknowledged']
    action: Literal['acknowledge','resolve']


def schema_state(connection):
    """Only recognize the complete owned schema; never repair partial tables implicitly."""
    inspector=sa.inspect(connection)
    tables=set(inspector.get_table_names())
    wanted=set(metadata.tables)
    if not tables.intersection(wanted): return 'missing'
    if not wanted.issubset(tables): return 'conflict'
    for table in metadata.tables.values():
        columns={c['name']:c for c in inspector.get_columns(table.name)}
        if set(columns) != set(table.c.keys()): return 'conflict'
        for c in table.c:
            if bool(columns[c.name]['nullable'])!=bool(c.nullable): return 'conflict'
            if str(columns[c.name]['type'].compile(dialect=connection.dialect)).upper()!=str(c.type.compile(dialect=connection.dialect)).upper(): return 'conflict'
        if inspector.get_pk_constraint(table.name)['constrained_columns'] != ['id']: return 'conflict'
        observed={tuple(c['column_names']) for c in inspector.get_unique_constraints(table.name)}
        expected={tuple(c.name for c in constraint.columns) for constraint in table.constraints if isinstance(constraint,sa.UniqueConstraint)}
        if not expected.issubset(observed): return 'conflict'
        checks={c['name'] for c in inspector.get_check_constraints(table.name)}
        if not {c.name for c in table.constraints if isinstance(c,sa.CheckConstraint)}.issubset(checks): return 'conflict'
        fks={(tuple(c['constrained_columns']),c['referred_table'],tuple(c['referred_columns'])) for c in inspector.get_foreign_keys(table.name)}
        expected_fks={(tuple(c.name for c in fk.columns),fk.referred_table.name,tuple(e.column.name for e in fk.elements)) for fk in table.foreign_key_constraints}
        if fks!=expected_fks: return 'conflict'
    return 'ready'

async def authorize(service, write=False):
    if service.scope.role_key!='owner': raise HTTPException(403,'Workspace owner required.')
    required=[P.EMPLOYEES_ALL_READ,P.MONITORING_ALL_READ,P.ANALYTICS_ALL_READ]
    if write: required.append(P.MONITORING_SETTINGS_MANAGE)
    if not all(service.permissions.has(p.value) for p in required): raise HTTPException(403,'Required workspace permissions are missing.')
    require_report_scope(service.reports_access, ReportScope.WORKSPACE)
    if service.scope.control_session is None: raise HTTPException(503,'Subscription authorization unavailable.')
    for feature in ('reports','monitoring'):
        await require_workspace_feature(service.scope.control_session, service.workspace_id, service.scope.user_id,feature)
    conn=await service.session.connection()
    if await conn.run_sync(schema_state)!='ready': raise HTTPException(503,'Occupation policy storage is not provisioned for this workspace. Contact the system administrator.')

async def employee_access(service, employee_id):
    end=now()
    query=ReportRunRequest(report=ReportKey.MONITORING_SUMMARY,scope=ReportScope.WORKSPACE,employee_id=employee_id,start_at=end-timedelta(days=1),end_at=end,limit=500)
    service._require_domain_permission(request=query)
    access=await service._analytics_access(query)
    if access.employee_ids!=frozenset({employee_id}): raise HTTPException(404,'Employee unavailable in report scope.')
    row=(await service.session.execute(sa.select(Employee.id).where(Employee.id==employee_id,Employee.is_active.is_(True)))).scalar_one_or_none()
    if row is None: raise HTTPException(404,'Employee unavailable in report scope.')

async def write_lock(session):
    # A single local transaction serializes publishing, review and decision changes.
    if session.get_bind().dialect.name!='postgresql': raise HTTPException(503,'PostgreSQL tenant storage required.')
    await session.execute(sa.select(sa.func.pg_advisory_xact_lock(LOCK_KEY)))

async def latest(session, key):
    return (await session.execute(sa.select(policies).where(policies.c.occupation_key==key).order_by(policies.c.version.desc()).limit(1))).mappings().first()

def public_policy(row):
    if row is None: return None
    return {k:v for k,v in row.items() if k!='occupation_key'}

async def read_policy(service, occupation):
    await authorize(service)
    try: key=occupation_key(occupation)
    except ValueError as exc: raise HTTPException(422,str(exc)) from exc
    return {'policy':public_policy(await latest(service.session,key))}

async def publish(service, request):
    await authorize(service,True)
    session=service.session
    await write_lock(session)
    key=occupation_key(request.occupation)
    previous=await latest(session,key)
    if (previous['id'] if previous else None)!=request.expected_revision:
        raise HTTPException(409,'Policy changed. Reload the current revision before publishing.')
    row=dict(id=uuid4(),occupation_key=key,occupation=request.occupation,version=previous['version']+1 if previous else 1,enabled=request.enabled,rules=[r.model_dump() for r in request.rules],threshold=request.review_threshold_seconds,published_by=service.scope.user_id,published_at=now())
    await session.execute(policies.insert().values(**row))
    await session.commit()
    return {'policy':public_policy(row)}


def candidate_key(policy_id, employee_id, start_at,end_at,kind,name):
    parts=[str(policy_id),str(employee_id),start_at.astimezone(timezone.utc).isoformat(),end_at.astimezone(timezone.utc).isoformat(),kind,name]
    return sha256(json.dumps(parts,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

async def run_saved_review(service, request):
    await authorize(service,True)
    session=service.session
    # Resolve immutable version first, then run existing R6 authorized report.
    row=(await session.execute(sa.select(policies).where(policies.c.id==request.policy_id))).mappings().first()
    if row is None or not row['enabled']: raise HTTPException(404,'Enabled policy revision not found.')
    reviewed=await build_occupation_review(service,OccupationReviewRequest(employee_id=request.employee_id,occupation=row['occupation'],rules=row['rules'],review_threshold_seconds=row['threshold'],start_at=request.start_at,end_at=request.end_at))
    await write_lock(session)
    current=await latest(session,row['occupation_key'])
    if current is None or current['id']!=row['id'] or not current['enabled']:
        raise HTTPException(409,'Policy changed during review. Reload the current policy.')
    created=0
    from sqlalchemy.dialects.postgresql import insert
    for section in ('applications','websites'):
        for c in reviewed[section]['review_candidates']:
            key=candidate_key(row['id'],request.employee_id,request.start_at,request.end_at,c['kind'],c['name'])
            values=dict(id=uuid4(),dedupe_key=key,policy_id=row['id'],policy_hash=reviewed['policy_hash'],employee_id=request.employee_id,start_at=request.start_at,end_at=request.end_at,kind=c['kind'],name=c['name'],duration_seconds=c['duration_seconds'],event_count=c['event_count'],status='open',created_by=service.scope.user_id,created_at=now())
            res=await session.execute(insert(alerts).values(**values).on_conflict_do_nothing(index_elements=[alerts.c.dedupe_key]).returning(alerts.c.id))
            if res.scalar_one_or_none() is not None: created+=1
    await session.commit()
    return {'created_alerts':created,'review':reviewed,'note':'Review candidates only. Repeated identical windows and policy revisions are deduplicated; first snapshot is retained.'}

async def list_alerts(service, employee_id, offset=0):
    await authorize(service)
    await employee_access(service,employee_id)
    rows=(await service.session.execute(sa.select(alerts).where(alerts.c.employee_id==employee_id).order_by(alerts.c.created_at.desc(),alerts.c.id).offset(offset).limit(51))).mappings().all()
    shown=rows[:50]; ids=[r['id'] for r in shown]
    history=(await service.session.execute(sa.select(decisions).where(decisions.c.alert_id.in_(ids)).order_by(decisions.c.decided_at,decisions.c.id))).mappings().all() if ids else []
    return {'items':[{**{k:v for k,v in r.items() if k!='dedupe_key'},'history':[dict(h) for h in history if h['alert_id']==r['id']]} for r in shown], 'next_offset':offset+50 if len(rows)>50 and offset<10000 else None}


def next_status(old, action):
    if (old,action)==('open','acknowledge'): return 'acknowledged'
    if (old,action)==('acknowledged','resolve'): return 'resolved'
    raise HTTPException(409,'Invalid decision transition.')

async def decide(service, alert_id, request):
    await authorize(service,True)
    await employee_access(service,request.employee_id)
    session=service.session
    await write_lock(session)
    row=(await session.execute(sa.select(alerts).where(alerts.c.id==alert_id,alerts.c.employee_id==request.employee_id))).mappings().first()
    if row is None: raise HTTPException(404,'Review candidate not found.')
    if row['status']!=request.expected_status: raise HTTPException(409,'Candidate status changed. Reload history.')
    status=next_status(row['status'],request.action)
    await session.execute(alerts.update().where(alerts.c.id==alert_id,alerts.c.status==row['status']).values(status=status))
    await session.execute(decisions.insert().values(id=uuid4(),alert_id=alert_id,from_status=row['status'],to_status=status,decided_by=service.scope.user_id,decided_at=now()))
    await session.commit()
    return {'id':alert_id,'status':status}


async def report_review_history(service, request):
    await authorize(service)
    await employee_access(service, request.employee_id)
    # Include only review windows wholly contained in the report period. Status is current.
    rows=(await service.session.execute(sa.select(alerts.c.id, alerts.c.policy_id, alerts.c.start_at, alerts.c.end_at,
        alerts.c.kind, alerts.c.name, alerts.c.duration_seconds, alerts.c.status, alerts.c.created_at)
        .where(alerts.c.employee_id==request.employee_id, alerts.c.start_at>=request.start_at, alerts.c.end_at<=request.end_at)
        .order_by(alerts.c.created_at.desc(),alerts.c.id).limit(26))).mappings().all()
    shown=rows[:25]
    ids=[r['id'] for r in shown]
    history=(await service.session.execute(sa.select(decisions.c.alert_id, decisions.c.from_status, decisions.c.to_status,
        decisions.c.decided_at, decisions.c.decided_by).where(decisions.c.alert_id.in_(ids))
        .order_by(decisions.c.decided_at, decisions.c.id))).mappings().all() if ids else []
    from fastapi.encoders import jsonable_encoder
    return jsonable_encoder({'note':'Stored review candidates with fully contained review windows. Status is current, not historical; these are not findings of misconduct.',
        'truncated':len(rows)>25,'items':[{**dict(r),'history':[dict(h) for h in history if h['alert_id']==r['id']]} for r in shown]})
