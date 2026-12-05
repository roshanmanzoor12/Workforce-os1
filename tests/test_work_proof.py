"""Exercise real transition helpers and endpoint bodies with synthetic identities.
No PostgreSQL, credentials, device capture or actual network calls.
"""
import argparse, ast, importlib.util, sys, unittest, uuid
from pathlib import Path
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from fastapi import HTTPException
from sqlalchemy import select, update
p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--installed',action='store_true');a,rest=p.parse_known_args();sys.argv=[sys.argv[0],*rest]
sys.path.insert(0,str(a.root.resolve()/'backend'))
root=a.root if a.installed else Path(__file__).resolve().parents[1]/'payload'
base=root/'backend/app/modules/agent_runtime'
from app.modules.agent_runtime.models import AgentRuntimeSession
from app.modules.agent_runtime.schemas import AgentRuntimeStartResponse
from app.modules.devices.models import Device
from app.modules.employees.models import Employee

def load(name, path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m
binding=load('app.modules.agent_runtime.login_binding',base/'login_binding.py')
proof=load('app.modules.agent_runtime.work_proof',base/'work_proof.py')
def route(path, name, ns):
    tree=ast.parse(path.read_text(encoding='utf-8-sig'));fn=next(x for x in tree.body if isinstance(x,ast.AsyncFunctionDef) and x.name==name);fn.decorator_list=[];fn.returns=None
    for arg in fn.args.args:arg.annotation=None
    exec(compile(ast.Module(body=[fn],type_ignores=[]),str(path),'exec'),ns)
    return ns[name]
class ProofTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime.now(timezone.utc);self.user,self.employee,self.login,self.device=[uuid.uuid4() for _ in range(4)];self.client='browser-tab-test';self.granted=self.now-timedelta(minutes=10)
        self.row=NS(state=proof.PENDING,user_id=self.user,employee_id=self.employee,client_session_id=binding.lease_key(self.login,self.device,self.client),started_at=self.now-timedelta(seconds=5),last_heartbeat_at=self.now)
    def confirm(self,**kw):
        args=dict(device_id=self.device,employee_id=self.employee,user_id=self.user,granted_at=self.granted,now=self.now);args.update(kw);return proof.confirmable(self.row,**args)
    def start(self,**kw):
        args=dict(login_id=self.login,device_id=self.device,employee_id=self.employee,user_id=self.user,client_id=self.client,granted_at=self.granted,now=self.now);args.update(kw);return proof.startable(self.row,**args)
    def test_pending_only_can_confirm(self): self.assertTrue(self.confirm());self.assertFalse(self.start())
    def test_wrong_device(self): self.assertFalse(self.confirm(device_id=uuid.uuid4()))
    def test_wrong_employee(self): self.assertFalse(self.confirm(employee_id=uuid.uuid4()))
    def test_wrong_user(self): self.assertFalse(self.confirm(user_id=uuid.uuid4()))
    def test_expired_challenge(self): self.row.started_at=self.now-timedelta(seconds=121);self.assertFalse(self.confirm())
    def test_future_challenge(self): self.row.started_at=self.now+timedelta(seconds=1);self.assertFalse(self.confirm())
    def test_new_consent_blocks_old_challenge(self): self.assertFalse(self.confirm(granted_at=self.now))
    def test_confirmed_can_start_only_once(self):
        self.row.state=proof.CONFIRMED;self.assertTrue(self.start());self.assertFalse(self.confirm());self.row.state='active';self.assertFalse(self.start())
    def test_other_tab(self): self.row.state=proof.CONFIRMED;self.assertFalse(self.start(client_id='another-tab'))
    def test_other_login(self): self.row.state=proof.CONFIRMED;self.assertFalse(self.start(login_id=uuid.uuid4()))
    def test_old_confirmed(self): self.row.state=proof.CONFIRMED;self.row.last_heartbeat_at=self.now-timedelta(seconds=121);self.assertFalse(self.start())
    def test_cancelled_never_revives(self): self.row.state='ended';self.assertFalse(self.confirm());self.assertFalse(self.start())
    def test_confirmation_after_old_consent(self): self.row.state=proof.CONFIRMED;self.assertFalse(self.start(granted_at=self.now))
    def test_no_absolute_expiry(self): self.row.started_at=self.now-timedelta(seconds=1801);self.assertTrue(proof.work_fresh(self.row,self.now))
    def test_fresh_and_stale_heartbeat(self): self.assertTrue(proof.work_fresh(self.row,self.now));self.row.last_heartbeat_at=self.now-timedelta(seconds=91);self.assertFalse(proof.work_fresh(self.row,self.now))

class EndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now=datetime.now(timezone.utc);self.user,self.employee,self.login,self.device,self.workspace=[uuid.uuid4() for _ in range(5)];self.client='browser-tab-test';self.granted=self.now-timedelta(minutes=10)
        self.row=NS(id=uuid.uuid4(),state=proof.PENDING,user_id=self.user,employee_id=self.employee,client_session_id=binding.lease_key(self.login,self.device,self.client),started_at=self.now-timedelta(seconds=5),last_heartbeat_at=self.now-timedelta(seconds=5))
        self.db=NS(scalar=AsyncMock(return_value=self.row),commit=AsyncMock(),execute=AsyncMock(),add=lambda row:None)
        self.ctx=NS(tenant_session=self.db,actor_user_id=self.user,workspace_id=self.workspace)
        self.current=AsyncMock(return_value=('eligible',self.device,self.granted));self.online=AsyncMock(return_value=True)
        ns=dict(verified_login_root=AsyncMock(return_value=self.login),current_employee=AsyncMock(return_value=NS(id=self.employee)),current_eligibility=self.current,utc_now=lambda:self.now,fresh_assigned_device=self.online,lock_employee_and_require_idle=AsyncMock(),normalize_client_session_id=lambda s:s,select=select,AgentRuntimeSession=AgentRuntimeSession,startable=proof.startable,HTTPException=HTTPException,RUNTIME_STATE_ACTIVE='active',assigned_device_ids=AsyncMock(return_value=[self.device]),AgentRuntimeStartResponse=AgentRuntimeStartResponse,HEARTBEAT_SECONDS=15,OFFLINE_AFTER_SECONDS=90)
        self.start=route(base/'router.py','start_agent_runtime',ns)
        self.payload=NS(challenge_id=self.row.id,client_session_id=self.client)
    async def test_browser_only_start_rejected(self):
        with self.assertRaises(HTTPException):await self.start(self.workspace,self.payload,None,self.ctx)
        self.db.commit.assert_not_awaited()
    async def test_native_then_start_transition(self):
        class Tenant:
            async def __aenter__(inner):return self.db
            async def __aexit__(inner,*args):pass
        self.db.scalar.side_effect=[NS(employee_id=self.employee), NS(id=self.employee,user_id=self.user),self.row]
        native=route(root/'backend/app/modules/devices/agent_router.py','confirm_work_challenge',dict(datetime=NS(now=lambda tz:self.now),timezone=timezone,tenant_session=lambda *args,**kw:Tenant(),select=select,Device=Device,Employee=Employee,AgentRuntimeSession=AgentRuntimeSession,current_eligibility=self.current,confirmable=proof.confirmable,CONFIRMED=proof.CONFIRMED,HTTPException=HTTPException))
        auth=NS(database_name='synthetic',cluster_key='synthetic',device_id=uuid.uuid4(),device_uuid=self.device)
        self.assertEqual(await native(self.payload,auth),{'confirmed':True});self.assertEqual(self.row.state,proof.CONFIRMED)
        self.db.scalar.side_effect=None;self.db.scalar.return_value=self.row
        response=await self.start(self.workspace,self.payload,None,self.ctx);self.assertTrue(response.active);self.assertEqual(response.session_id,self.row.id);self.assertEqual(self.row.state,'active')
        with self.assertRaises(HTTPException):await self.start(self.workspace,self.payload,None,self.ctx)
        self.assertEqual(self.db.commit.await_count,2)
    async def test_offline_no_start(self):
        self.row.state=proof.CONFIRMED;self.online.return_value=False
        with self.assertRaises(HTTPException):await self.start(self.workspace,self.payload,None,self.ctx)
        self.db.commit.assert_not_awaited()
    async def test_revoked_consent_no_start(self):
        self.row.state=proof.CONFIRMED;self.current.return_value=('consent_required',None,None)
        with self.assertRaises(HTTPException):await self.start(self.workspace,self.payload,None,self.ctx)
        self.db.commit.assert_not_awaited()
    async def test_confirmed_for_wrong_tab_no_start(self):
        self.row.state=proof.CONFIRMED;self.payload.client_session_id='wrong-tab'
        with self.assertRaises(HTTPException):await self.start(self.workspace,self.payload,None,self.ctx)
        self.db.commit.assert_not_awaited()
    async def test_ingestion_blocks_no_lease(self):
        self.db.scalar.return_value=NS(employee_id=self.employee)
        guard=route(base/'ingestion_guard.py','require_work_ingestion',dict(datetime=NS(now=lambda tz:self.now),timezone=timezone,timedelta=timedelta,HTTPException=HTTPException,select=select,Device=Device,AgentRuntimeSession=AgentRuntimeSession,active_runtime_id=AsyncMock(return_value=None)))
        auth=NS(device_id=uuid.uuid4(),device_uuid=self.device)
        with self.assertRaises(HTTPException):await guard(self.db,auth,self.now)
    async def test_ingestion_blocks_pre_session_observation(self):
        self.row.state='active';self.db.scalar.side_effect=[NS(employee_id=self.employee),self.row]
        guard=route(base/'ingestion_guard.py','require_work_ingestion',dict(datetime=NS(now=lambda tz:self.now),timezone=timezone,timedelta=timedelta,HTTPException=HTTPException,select=select,Device=Device,AgentRuntimeSession=AgentRuntimeSession,active_runtime_id=AsyncMock(return_value=self.row.id),current_eligibility=self.current,belongs_to_assignment=binding.belongs_to_assignment,work_fresh=proof.work_fresh,as_utc=proof.utc))
        auth=NS(device_id=uuid.uuid4(),device_uuid=self.device)
        with self.assertRaises(HTTPException):await guard(self.db,auth,self.now-timedelta(seconds=30))
    async def test_ingestion_allows_current_observation(self):
        self.row.state='active';self.db.scalar.side_effect=[NS(employee_id=self.employee),self.row]
        guard=route(base/'ingestion_guard.py','require_work_ingestion',dict(datetime=NS(now=lambda tz:self.now),timezone=timezone,timedelta=timedelta,HTTPException=HTTPException,select=select,Device=Device,AgentRuntimeSession=AgentRuntimeSession,active_runtime_id=AsyncMock(return_value=self.row.id),current_eligibility=self.current,belongs_to_assignment=binding.belongs_to_assignment,work_fresh=proof.work_fresh,as_utc=proof.utc))
        auth=NS(device_id=uuid.uuid4(),device_uuid=self.device)
        await guard(self.db,auth,self.now)

class WiringTests(unittest.TestCase):
    def test_guard_precedes_persistence(self):
        for mod,action in [('activity','record_state'),('app_tracking','record_observation'),('website_tracking','record_observation')]:
            s=(root/f'backend/app/modules/{mod}/agent_router.py').read_text(encoding='utf-8-sig');self.assertLess(s.index('await require_work_ingestion('),s.index('await '+('activity_service.' if mod=='activity' else 'coordinator.')+action))
    def test_no_browser_start_in_workspace_effect(self):
        s=(root/'apps/web/contexts/workspace-context.tsx').read_text();self.assertNotIn('/agent-runtime/start',s)
        s=(root/'apps/web/components/monitoring/verified-work-session.tsx').read_text();self.assertIn('onClick={() => void start()}',s);self.assertIn('local("confirm-work"',s)
    def test_native_proof_no_capture_or_secret_response(self):
        s=(root/'WorkforceOS-AutoEnroll-Next/bridge/WorkSessionProof.cs').read_text();self.assertLess(s.index('if (answer != 6 ||'),s.index('await CallAsync(challenge'));self.assertIn('AllowAutoRedirect = false',s);self.assertIn('migrate: false',s);self.assertNotIn('ScreenCapture',s)
if __name__=='__main__':unittest.main(verbosity=2)
