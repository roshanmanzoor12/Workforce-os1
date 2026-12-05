"""Read-only device evidence, separate from advertised monitoring capability."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID
from fastapi import HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.db.tenant_dependency import TenantScope

REQUIRED = ('devices', 'employees', 'desktop_agent_devices', 'agent_runtime_sessions',
            'monitoring_consents', 'activity_state_events', 'app_observations',
            'website_observations')


def visibility(role, permissions):
    # No role-only permission fallback. Team scope is deliberately not expanded.
    if not isinstance(permissions, frozenset):
        return None
    if role == 'owner' and {'devices.all.read', 'monitoring.all.read'} <= permissions:
        return 'all'
    if permissions & {'devices.self.read', 'devices.all.read'} and permissions & {'monitoring.self.read', 'monitoring.all.read'}:
        return 'self'
    return None


def recent(stamp, now, seconds):
    if stamp is None or stamp.tzinfo is None:
        return False
    return 0 <= (now - stamp).total_seconds() <= seconds


def evidence(stamp, now):
    return {'last_received_at': stamp.isoformat() if stamp else None,
            'state': 'never_received' if stamp is None else ('recent_receipt' if recent(stamp, now, 120) else 'older_receipt')}


# All joins use the assigned employee and authenticated installation UUID; no hostname matching.
SQL = '''SELECT d.id, d.device_uuid, d.hostname, d.agent_version, d.last_seen_at,
       d.is_active, d.status, COALESCE(e.is_active,false) AS employee_active,
       EXISTS(SELECT 1 FROM public.monitoring_consents c WHERE c.user_id=e.user_id
         AND c.granted IS TRUE AND c.revoked_at IS NULL) AS disclosure_granted,
       (SELECT count(*) FROM public.desktop_agent_devices a WHERE a.installation_id=d.device_uuid
         AND a.employee_id=e.id AND a.user_id=e.user_id AND NOT a.is_disabled) AS desktop_matches,
       (SELECT max(r.last_heartbeat_at) FROM public.agent_runtime_sessions r WHERE r.employee_id=e.id
         AND r.user_id=e.user_id AND r.state='active'
         AND r.client_session_id LIKE ('v4:' || repeat('_',32) || ':' || replace(d.device_uuid::text,'-','') || ':' || repeat('_',22))
         AND r.started_at <= r.last_heartbeat_at AND r.started_at <= now()
         AND EXISTS(SELECT 1 FROM public.monitoring_consents c WHERE c.user_id=e.user_id
           AND c.granted IS TRUE AND c.revoked_at IS NULL AND r.started_at >= c.granted_at)
         AND r.last_heartbeat_at <= now()) AS runtime_last,
       (SELECT max(x.received_at) FROM public.activity_state_events x WHERE x.device_id=d.id AND x.employee_id=e.id) AS activity_last,
       (SELECT max(x.received_at) FROM public.app_observations x WHERE x.device_id=d.id AND x.employee_id=e.id) AS app_last,
       (SELECT max(x.received_at) FROM public.website_observations x WHERE x.device_id=d.id AND x.employee_id=e.id) AS website_last
FROM public.devices d LEFT JOIN public.employees e ON e.id=d.employee_id
WHERE (:all_visible OR (e.user_id=:actor AND e.is_active IS TRUE))
ORDER BY d.id LIMIT :limit OFFSET :offset'''

# Keep the existing visibility predicate when selecting an individual registered device.
DEVICE_SQL = SQL.replace("ORDER BY d.id", "AND d.id = :device_id ORDER BY d.id")


def project(row, now):
    enabled = bool(row['is_active'] and row['status'] not in ('disabled', 'revoked'))
    online = enabled and recent(row['last_seen_at'], now, 90)
    runtime = bool(online and row['employee_active'] and row['disclosure_granted'] and recent(row['runtime_last'], now, 90))
    disclosure = bool(row['disclosure_granted'])
    return {'device_id': str(row['id']), 'device_uuid': str(row['device_uuid']),
            'hostname': row['hostname'], 'agent_version': row['agent_version'],
            'device_enabled': enabled, 'online': online,
            'last_heartbeat_at': row['last_seen_at'].isoformat() if row['last_seen_at'] else None,
            'employee_active': bool(row['employee_active']),
            'desktop_matches': row['desktop_matches'], 'employee_runtime_fresh': runtime,
            'disclosure_granted': disclosure,
            'observations': {k: evidence(row[v], now) if disclosure else {'state': 'disclosure_not_granted', 'last_received_at': None}
                for k,v in [('activity','activity_last'),('applications','app_last'),('websites','website_last')]},
            'live_screen': 'not_tested_by_this_endpoint'}


async def get_component_health(scope: TenantScope,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0, le=10000)] = 0,
        device_id: Annotated[UUID | None, Query()] = None):
    access = visibility(scope.role_key, scope.effective_permissions)
    if access is None:
        raise HTTPException(403, 'Device and monitoring read permissions required; team-only scope not supported.')
    try:
        # Missing schema is an explicit unavailable state, never a false zero.
        for table in REQUIRED:
            present = await scope.session.scalar(text('SELECT to_regclass(:name)'), {'name': 'public.' + table})
            if present is None:
                raise HTTPException(503, 'Device health schema is not ready in this workspace.')
        now = await scope.session.scalar(text('SELECT now()'))
        params = {'all_visible': access == 'all', 'actor': scope.user_id, 'limit': limit+1, 'offset': offset}
        statement = SQL
        if device_id is not None:
            statement = DEVICE_SQL
            params['device_id'] = device_id
            params['offset'] = 0
        result = await scope.session.execute(text(statement), params)
        rows = result.mappings().all()
    except SQLAlchemyError:
        raise HTTPException(503, 'Device health evidence is unavailable.') from None
    return {'generated_at': now.isoformat(), 'scope': access, 'online_timeout_seconds': 90,
            'recent_receipt_seconds': 120, 'has_more': len(rows)>limit,
            'items': [project(r, now) for r in rows[:limit]]}
