"""Execute the real release SQL statements against synthetic SQLite data.
No project database connections, employee data, or monitoring actions.
"""
import argparse
import importlib.util
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from sqlalchemy import create_engine, MetaData, Table, Column, select, update

parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True, type=Path)
parser.add_argument('--installed', action='store_true')
args, remaining = parser.parse_known_args()
sys.argv = [sys.argv[0], *remaining]
sys.path.insert(0, str(args.root.resolve() / 'backend'))
from app.modules.agent_runtime.models import AgentRuntimeSession
from app.modules.devices.models import Device
from app.modules.employees.models import Employee
from app.modules.monitoring.models import MonitoringConsent, MonitoringLiveSession
from app.modules.desktop_agent.models import DesktopAgentDevice
from app.modules.live_monitoring.models import LiveScreenSession

binding_path = (args.root if args.installed else Path(__file__).resolve().parents[1] / 'payload') / 'backend/app/modules/agent_runtime/login_binding.py'
spec_binding = importlib.util.spec_from_file_location('app.modules.agent_runtime.login_binding', binding_path)
binding = importlib.util.module_from_spec(spec_binding)
sys.modules[spec_binding.name] = binding
spec_binding.loader.exec_module(binding)
proof_path = binding_path.parent / 'work_proof.py'
proof_spec = importlib.util.spec_from_file_location('app.modules.agent_runtime.work_proof', proof_path)
proof = importlib.util.module_from_spec(proof_spec)
sys.modules[proof_spec.name] = proof
proof_spec.loader.exec_module(proof)

if args.installed:
    from app.modules.agent_runtime import authorization as policy
else:
    source = Path(__file__).resolve().parents[1] / 'payload/backend/app/modules/agent_runtime/authorization.py'
    spec = importlib.util.spec_from_file_location('release_policy', source)
    policy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(policy)

class Adapter:
    def __init__(self, connection): self.connection = connection
    async def scalar(self, statement): return self.connection.scalar(statement)
    async def execute(self, statement): return self.connection.execute(statement)

class AuthorizationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = create_engine('sqlite:///:memory:')
        self.conn = self.engine.connect()
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.conn.close)
        metadata = MetaData()
        definitions = {
            Employee: 'id user_id is_active employment_status',
            MonitoringConsent: 'id user_id granted granted_at revoked_at',
            Device: 'id device_uuid employee_id is_active status',
            AgentRuntimeSession: 'id user_id employee_id client_session_id state started_at last_heartbeat_at ended_at end_reason',
            DesktopAgentDevice: 'id user_id',
            MonitoringLiveSession: 'id device_id status ended_at end_reason updated_at',
            LiveScreenSession: 'id employee_id status ended_at end_reason',
        }
        self.tables = {}
        for model, names in definitions.items():
            source = model.__table__
            self.tables[model] = Table(source.name, metadata, *[
                Column(n, source.c[n].type, primary_key=(n=='id')) for n in names.split()
            ])
        metadata.create_all(self.conn)
        self.db = Adapter(self.conn)
        self.now = datetime.now(timezone.utc)
        self.employee, self.user, self.device, self.lease = [uuid4() for _ in range(4)]
        self.put(Employee, id=self.employee, user_id=self.user, is_active=True, employment_status='active')
        self.put(MonitoringConsent, user_id=self.user, granted=True, granted_at=self.now-timedelta(minutes=10))
        self.put(Device, device_uuid=self.device, employee_id=self.employee, is_active=True, status='active')
        self.put(AgentRuntimeSession, id=self.lease, employee_id=self.employee, user_id=self.user,
                 state='active', client_session_id=binding.lease_key(uuid4(), self.device, 'browser-tab'), started_at=self.now-timedelta(minutes=5), last_heartbeat_at=self.now)
    def put(self, model, **fields):
        fields.setdefault('id', uuid4())
        self.conn.execute(self.tables[model].insert().values(**fields))
        return fields['id']
    def change(self, model, **values):
        self.conn.execute(self.tables[model].update().values(**values))
    async def active(self, **overrides):
        params = dict(employee_id=self.employee, device_uuid=self.device, now=self.now, user_id=self.user)
        params.update(overrides)
        return await policy.active_runtime_id(self.db, **params)
    async def test_current_lease(self): self.assertEqual(await self.active(), self.lease)
    async def test_prior_v3_lease_rejected(self):
        self.change(AgentRuntimeSession, client_session_id=binding.lease_key(uuid4(),self.device,'tab').replace('v4:', 'v3:'))
        self.assertIsNone(await self.active())
    async def test_proof_pending_not_active(self):
        self.change(AgentRuntimeSession, state=proof.PENDING)
        self.assertIsNone(await self.active())
    async def test_proof_confirmed_not_active(self):
        self.change(AgentRuntimeSession, state=proof.CONFIRMED)
        self.assertIsNone(await self.active())
    async def test_long_session_with_fresh_heartbeat(self):
        self.change(MonitoringConsent, granted_at=self.now-timedelta(hours=2))
        self.change(AgentRuntimeSession, started_at=self.now-timedelta(minutes=31))
        self.assertEqual(await self.active(), self.lease)
    async def test_future_heartbeat(self):
        self.change(AgentRuntimeSession, last_heartbeat_at=self.now+timedelta(seconds=1))
        self.assertIsNone(await self.active())
    async def test_pending_confirmation_cancelled_on_logout(self):
        self.change(AgentRuntimeSession, state=proof.PENDING)
        await policy.end_user_monitoring(self.db, user_id=self.user, now=self.now, reason='employee_logout')
        self.assertEqual(self.conn.scalar(select(self.tables[AgentRuntimeSession].c.state)), 'ended')
    async def test_reassigned_device_does_not_inherit_lease(self):
        new = uuid4()
        self.change(Device, device_uuid=new)
        self.assertIsNone(await self.active(device_uuid=new))
    async def test_legacy_unbound_lease_rejected(self):
        self.change(AgentRuntimeSession, client_session_id='legacy-browser-tab')
        self.assertIsNone(await self.active())
    async def test_malformed_binding_rejected(self):
        self.change(AgentRuntimeSession, client_session_id='v3:'+'z'*32+':'+self.device.hex+':'+ 'a'*22)
        self.assertIsNone(await self.active())
    async def test_wrong_device(self): self.assertIsNone(await self.active(device_uuid=uuid4()))
    async def test_wrong_user(self): self.assertIsNone(await self.active(user_id=uuid4()))
    async def test_missing_consent(self):
        self.conn.execute(self.tables[MonitoringConsent].delete())
        self.assertIsNone(await self.active())
    async def test_revoked_consent(self):
        self.change(MonitoringConsent, revoked_at=self.now)
        self.assertIsNone(await self.active())
    async def test_new_consent_does_not_revive_old_lease(self):
        self.change(MonitoringConsent, granted_at=self.now)
        self.assertIsNone(await self.active())
    async def test_missing_consent_timestamp(self):
        self.change(MonitoringConsent, granted_at=None)
        self.assertIsNone(await self.active())
    async def test_inactive_employee(self):
        self.change(Employee, employment_status='terminated')
        self.assertIsNone(await self.active())
    async def test_stale_heartbeat(self):
        self.change(AgentRuntimeSession, last_heartbeat_at=self.now-timedelta(seconds=91))
        self.assertIsNone(await self.active())
    async def test_wrong_lease_user(self):
        self.change(AgentRuntimeSession, user_id=uuid4())
        self.assertIsNone(await self.active())
    async def test_ambiguous_assignment_including_offline(self):
        self.put(Device, device_uuid=uuid4(), employee_id=self.employee, is_active=True, status='offline')
        self.assertIsNone(await self.active())
        self.assertEqual((await policy.current_eligibility(self.db, employee_id=self.employee))[0], 'device_assignment_ambiguous')
    async def test_disabled_device(self):
        self.change(Device, status='disabled')
        self.assertIsNone(await self.active())
    async def test_revocation_scope_and_history(self):
        other_user, other_employee = uuid4(), uuid4()
        self.put(Employee, id=other_employee, user_id=other_user, is_active=True, employment_status='active')
        desktop = self.put(DesktopAgentDevice, user_id=self.user)
        old = self.put(MonitoringLiveSession, device_id=desktop, status='active')
        requested = self.put(LiveScreenSession, employee_id=self.employee, status='requested')
        accepted = self.put(LiveScreenSession, employee_id=self.employee, status='accepted')
        active = self.put(LiveScreenSession, employee_id=self.employee, status='active')
        denied = self.put(LiveScreenSession, employee_id=self.employee, status='denied')
        foreign = self.put(LiveScreenSession, employee_id=other_employee, status='active')
        ids = await policy.end_user_monitoring(self.db, user_id=self.user, now=self.now)
        self.assertEqual(set(ids), {requested, accepted, active})
        live = self.tables[LiveScreenSession]
        states = dict(self.conn.execute(select(live.c.id, live.c.status)).all())
        self.assertEqual(states[denied], 'denied')
        self.assertEqual(states[foreign], 'active')
        self.assertEqual(states[active], 'ended')
        self.assertIsNone(await self.active())
        legacy = self.tables[MonitoringLiveSession]
        self.assertEqual(self.conn.scalar(select(legacy.c.status).where(legacy.c.id==old)), 'ended')
        self.assertEqual(await policy.end_user_monitoring(self.db, user_id=self.user, now=self.now), [])

    async def test_logout_preserves_consent_and_other_users(self):
        other_user, other_employee = uuid4(), uuid4()
        self.put(Employee, id=other_employee, user_id=other_user, is_active=True, employment_status='active')
        foreign_lease = self.put(AgentRuntimeSession, employee_id=other_employee, user_id=other_user,
            state='active', started_at=self.now, last_heartbeat_at=self.now)
        active = self.put(LiveScreenSession, employee_id=self.employee, status='active')
        foreign = self.put(LiveScreenSession, employee_id=other_employee, status='active')
        self.assertEqual(await policy.end_user_monitoring(self.db, user_id=self.user, now=self.now, reason='employee_logout'), [active])
        r = self.tables[AgentRuntimeSession]
        self.assertEqual(self.conn.scalar(select(r.c.state).where(r.c.id==foreign_lease)), 'active')
        self.assertEqual(self.conn.scalar(select(r.c.end_reason).where(r.c.id==self.lease)), 'employee_logout')
        live = self.tables[LiveScreenSession]
        self.assertEqual(self.conn.scalar(select(live.c.status).where(live.c.id==foreign)), 'active')
        self.assertEqual(self.conn.scalar(select(live.c.end_reason).where(live.c.id==active)), 'employee_logout')
        c = self.tables[MonitoringConsent]
        self.assertTrue(self.conn.scalar(select(c.c.granted).where(c.c.user_id==self.user)))
        self.assertIsNone(self.conn.scalar(select(c.c.revoked_at).where(c.c.user_id==self.user)))
        self.assertIsNone(await self.active())
        self.assertEqual(await policy.end_user_monitoring(self.db, user_id=self.user, now=self.now, reason='employee_logout'), [])

    async def test_unknown_stop_reason_rejected_without_write(self):
        with self.assertRaises(ValueError):
            await policy.end_user_monitoring(self.db, user_id=self.user, now=self.now, reason='invalid')
        self.assertEqual(await self.active(), self.lease)

if __name__ == '__main__': unittest.main(verbosity=2)
