"""Explicit, report-time occupation policy review; never starts or changes collection."""
from datetime import datetime, timedelta
from hashlib import sha256
import json
import re
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select

from app.modules.analytics.service import AnalyticsService
from app.modules.billing.workspace_billing import require_workspace_feature
from app.modules.employees.models import Employee
from app.modules.reports.permissions import require_report_scope
from app.modules.reports.schemas import ReportKey, ReportRunRequest, ReportScope
from app.modules.workspace_permissions.permissions import WorkspacePermission as P

Kind = Literal['application', 'website']
Classification = Literal['work_related', 'non_work_related', 'unclassified']


def normalized(kind, value):
    if not isinstance(value, str):
        return None
    name = value.strip().lower()
    if kind == 'website':
        # Domain only. No full URLs, query strings, paths, regexes or wildcards.
        name = name.rstrip('.')
        if name.startswith('www.'):
            name = name[4:]
        if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+', name) or len(name)>253:
            return None
    elif not re.fullmatch(r'[a-z0-9][a-z0-9 ._+()\-]{0,149}', name):
        return None
    return name


class Rule(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Kind
    name: str = Field(min_length=1, max_length=253)
    classification: Literal['work_related','non_work_related']

    @model_validator(mode='after')
    def canonical_name(self):
        name = normalized(self.kind, self.name)
        if name is None:
            raise ValueError('Use exact application names or domain names, not URLs or wildcards.')
        self.name = name
        return self


class OccupationReviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    employee_id: UUID
    occupation: str = Field(min_length=1, max_length=150)
    start_at: datetime
    end_at: datetime
    rules: list[Rule] = Field(min_length=1, max_length=100)
    review_threshold_seconds: int = Field(default=300, ge=60, le=86400)

    @field_validator('occupation')
    @classmethod
    def trim_occupation(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Occupation is required.')
        return value

    @model_validator(mode='after')
    def valid_request(self):
        if self.start_at.utcoffset() is None or self.end_at.utcoffset() is None:
            raise ValueError('Use timezone-aware timestamps.')
        if not timedelta(0) < self.end_at-self.start_at <= timedelta(days=31):
            raise ValueError('Choose a range of at most 31 days.')
        keys = [(r.kind,r.name) for r in self.rules]
        if len(set(keys)) != len(keys):
            raise ValueError('Duplicate application/domain rule.')
        return self


def policy_snapshot(request):
    policy = {'occupation':request.occupation.casefold(), 'rules': sorted((r.model_dump() for r in request.rules),key=lambda r:(r['kind'],r['name'])), 'review_threshold_seconds':request.review_threshold_seconds, 'algorithm':'exact-name-v1'}
    version = sha256(json.dumps(policy, sort_keys=True, ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    return policy, version


def assess_usage(kind, payload, request):
    """Evaluate existing top-ten usage list; never infer unobserved time."""
    field = 'top_apps' if kind=='application' else 'top_websites'
    rules = {(r.kind,r.name):r.classification for r in request.rules}
    totals = {'work_related':0,'non_work_related':0,'unclassified':0}
    entries=[]; candidates=[]
    for row in payload.get(field, []):
        seconds = row['duration_seconds']
        if not isinstance(seconds,int) or isinstance(seconds,bool) or seconds<0:
            raise ValueError('Invalid analytics duration.')
        key = normalized(kind,row['name'])
        category = rules.get((kind,key),'unclassified')
        totals[category] += seconds
        entry={'name':key if key is not None else '(unsupported name)', 'duration_seconds':seconds,'event_count':row['event_count'],'classification':category}
        entries.append(entry)
        if category=='non_work_related' and seconds>=request.review_threshold_seconds:
            candidates.append({**entry,'kind':kind,'status':'review_required','reason':'Explicit rule and configured observed-duration threshold matched.'})
    displayed=sum(totals.values()); total=payload['total_seconds']
    remainder=total-displayed if isinstance(total,int) and total>=displayed else None
    return {'items':entries,'classified_top_list_seconds':totals,'reported_total_seconds':total,'outside_top_list_seconds':remainder,'review_candidates':candidates}


async def build_occupation_review(service, request):
    # Owner only; no broader employee read than the existing reports.
    if service.scope.role_key != 'owner':
        raise HTTPException(403,'Workspace owner required for this review.')
    required=(P.EMPLOYEES_ALL_READ,P.MONITORING_ALL_READ,P.ANALYTICS_ALL_READ)
    if not all(service.permissions.has(p.value) for p in required):
        raise HTTPException(403,'Employee, monitoring and analytics permissions required.')
    require_report_scope(service.reports_access,ReportScope.WORKSPACE)
    if service.scope.control_session is None:
        raise HTTPException(503,'Subscription authorization unavailable.')
    await require_workspace_feature(service.scope.control_session,service.workspace_id,service.scope.user_id,'reports')
    await require_workspace_feature(service.scope.control_session,service.workspace_id,service.scope.user_id,'monitoring')
    query=ReportRunRequest(report=ReportKey.MONITORING_SUMMARY,scope=ReportScope.WORKSPACE,employee_id=request.employee_id,start_at=request.start_at,end_at=request.end_at,limit=500)
    service._require_domain_permission(request=query)
    access=await service._analytics_access(query)
    if access.employee_ids != frozenset({request.employee_id}):
        raise HTTPException(404,'Employee is not available in this report scope.')
    employee=(await service.session.execute(select(Employee.id,Employee.job_title).where(Employee.id==request.employee_id,Employee.is_active.is_(True)))).one_or_none()
    if employee is None:
        raise HTTPException(404,'Employee is not available in this report scope.')
    if not employee.job_title or employee.job_title.strip().casefold()!=request.occupation.casefold():
        raise HTTPException(409,'Policy occupation must match the current employee job title exactly.')
    analytics=AnalyticsService(service.session); window=service._window(query)
    apps=await analytics.apps(workspace_id=service.workspace_id,access=access,window=window)
    sites=await analytics.websites(workspace_id=service.workspace_id,access=access,window=window)
    policy,version=policy_snapshot(request)
    return {'employee_id':str(request.employee_id),'occupation':employee.job_title,'start_at':request.start_at.isoformat(),'end_at':request.end_at.isoformat(),'policy_snapshot':policy,'policy_hash':version,'applications':assess_usage('application',apps.model_dump(mode='json'),request),'websites':assess_usage('website',sites.model_dump(mode='json'),request),'note':'Report-time rules and current job title only. Top-ten lists are incomplete and application/browser durations can overlap. Unmatched entries are unclassified. Review candidates are not proof of misconduct or productivity. No persistent policy or alert is created.'}
