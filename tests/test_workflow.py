"""Real SQL queries against synthetic data; scheduler window/policy and source tests."""
import argparse, importlib.util, sys, unittest, types, ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from sqlalchemy import create_engine, MetaData, Table, Column, update, select
p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--installed',action='store_true');a,rest=p.parse_known_args();sys.argv=[sys.argv[0],*rest]
sys.path.insert(0,str(a.root/'backend'))
from app.modules.agent_runtime.models import AgentRuntimeSession
from app.modules.devices.models import Device
from app.modules.employees.models import Employee
from app.modules.monitoring.models import MonitoringConsent, MonitoringLiveSession
from app.modules.desktop_agent.models import DesktopAgentDevice
from app.modules.live_monitoring.models import LiveScreenSession
source=a.root if a.installed else Path(__file__).resolve().parents[1]/'payload'
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,source/path)
    m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m
binding=load('app.modules.agent_runtime.login_binding','backend/app/modules/agent_runtime/login_binding.py')
policy=load('app.modules.agent_runtime.authorization','backend/app/modules/agent_runtime/authorization.py')
status=load('app.modules.agent_runtime.work_status','backend/app/modules/agent_runtime/work_status.py')
maintenance=load('workspace_maintenance','backend/app/modules/reports/workspace_maintenance.py')
class Adapter:
    def __init__(self, conn):self.conn=conn
    async def scalar(self,s):return self.conn.scalar(s)
    async def execute(self,s):return self.conn.execute(s)
class WorkStatusTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine=create_engine('sqlite:///:memory:');self.conn=self.engine.connect();self.addCleanup(self.engine.dispose);self.addCleanup(self.conn.close)
        md=MetaData();self.tables={}
        for model, names in {Employee:'id user_id is_active employment_status',MonitoringConsent:'id user_id granted granted_at revoked_at',Device:'id device_uuid employee_id is_active status hostname last_seen_at',AgentRuntimeSession:'id user_id employee_id client_session_id state started_at last_heartbeat_at'}.items():
            t=model.__table__;self.tables[model]=Table(t.name,md,*[Column(n,t.c[n].type,primary_key=n=='id') for n in names.split()])
        md.create_all(self.conn)
        self.now=datetime.now(timezone.utc);self.user,self.employee,self.device,self.login= [uuid4() for _ in range(4)]
        self.context=types.SimpleNamespace(actor_user_id=self.user,tenant_session=Adapter(self.conn))
        self.put(Employee,id=self.employee,user_id=self.user,is_active=True,employment_status='active')
        self.put(MonitoringConsent,user_id=self.user,granted=True,granted_at=self.now-timedelta(minutes=20))
        self.put(Device,device_uuid=self.device,employee_id=self.employee,is_active=True,status='active',hostname='Test PC',last_seen_at=self.now)
        self.put(AgentRuntimeSession,user_id=self.user,employee_id=self.employee,client_session_id=binding.lease_key(self.login,self.device,'tab'),state='active',started_at=self.now-timedelta(minutes=1),last_heartbeat_at=self.now)
    def put(self,model,**values):self.conn.execute(self.tables[model].insert().values(id=values.pop('id',uuid4()),**values))
    async def read(self,login=None):return await status.read_work_status(self.context,login_id=login or self.login,now=self.now)
    async def test_authorized_not_physical_proof(self):
        s=await self.read();self.assertEqual(s['state'],'work_authorized');self.assertTrue(s['work_authorized']);self.assertTrue(s['device_online']);self.assertFalse(s['physical_device_verified'])
    async def test_wrong_login(self):self.assertFalse((await self.read(uuid4()))['work_authorized'])
    async def test_other_user(self):
        self.context.actor_user_id=uuid4();s=await self.read();self.assertEqual(s['state'],'no_employee_profile');self.assertIsNone(s['assigned_device'])
    async def test_revoked_consent(self):
        self.conn.execute(update(self.tables[MonitoringConsent]).values(revoked_at=self.now,granted=False));s=await self.read();self.assertEqual(s['state'],'consent_required');self.assertFalse(s['work_authorized'])
    async def test_offline_device(self):
        self.conn.execute(update(self.tables[Device]).values(last_seen_at=self.now-timedelta(minutes=2)));s=await self.read();self.assertEqual(s['state'],'device_offline');self.assertFalse(s['device_online'])
    async def test_expired_lease(self):
        self.conn.execute(update(self.tables[AgentRuntimeSession]).values(last_heartbeat_at=self.now-timedelta(minutes=2)));self.assertFalse((await self.read())['work_authorized'])
    async def test_future_heartbeat(self):
        self.conn.execute(update(self.tables[Device]).values(last_seen_at=self.now+timedelta(seconds=1)));self.assertFalse((await self.read())['device_online'])
    async def test_multiple_devices(self):
        self.put(Device,device_uuid=uuid4(),employee_id=self.employee,is_active=True,status='offline',hostname='Another PC');self.assertEqual((await self.read())['state'],'device_assignment_ambiguous')
    async def test_old_consent_lease(self):
        self.conn.execute(update(self.tables[MonitoringConsent]).values(granted_at=self.now));self.assertFalse((await self.read())['work_authorized'])
class MaintenanceTests(unittest.TestCase):
    def test_daily_weekly_windows(self):
        now=datetime(2026,12,2,18,10,tzinfo=timezone.utc);d,w=maintenance.completed_windows(now)
        self.assertEqual(d,('daily',datetime(2026,12,1,tzinfo=timezone.utc),datetime(2026,12,2,tzinfo=timezone.utc)))
        self.assertEqual(w,('weekly',datetime(2026,11,23,tzinfo=timezone.utc),datetime(2026,11,30,tzinfo=timezone.utc)))
    def test_monday_boundary(self):
        now=datetime(2026,11,30,tzinfo=timezone.utc);self.assertEqual(maintenance.completed_windows(now)[1][2],now)
    def test_timezone_normalized(self):
        now=datetime(2026,12,2,1,tzinfo=timezone(timedelta(hours=5)));self.assertEqual(maintenance.completed_windows(now)[0][2],datetime(2026,12,1,tzinfo=timezone.utc))
    def test_naive_rejected(self):
        with self.assertRaises(ValueError):maintenance.completed_windows(datetime(2026,12,2))
    def test_policy_enabled_before_window(self):
        start=datetime(2026,12,1,tzinfo=timezone.utc)
        self.assertFalse(maintenance.eligible_policy(None,start));self.assertFalse(maintenance.eligible_policy({'enabled':False,'published_at':start},start));self.assertFalse(maintenance.eligible_policy({'enabled':True,'published_at':start+timedelta(seconds=1)},start));self.assertTrue(maintenance.eligible_policy({'enabled':True,'published_at':start},start))
    def test_status_route_verified_login(self):
        tree=ast.parse((source/'backend/app/modules/agent_runtime/router.py').read_text());fn=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='my_runtime_status');self.assertIn('await verified_login_root',ast.unparse(fn));self.assertIn('await read_work_status',ast.unparse(fn));self.assertNotIn('commit(',ast.unparse(fn))
if __name__=='__main__':unittest.main(verbosity=2)
