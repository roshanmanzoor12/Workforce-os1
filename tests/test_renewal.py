"""Renewal proof tests using exact source functions and synthetic device/tenant rows."""
import argparse, ast, importlib.util, sys, unittest, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from fastapi import HTTPException
from sqlalchemy import select
p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--installed',action='store_true');a,rest=p.parse_known_args();sys.argv=[sys.argv[0],*rest]
sys.path.insert(0,str(a.root.resolve()/'backend'))
from app.modules.agent_runtime.models import AgentRuntimeSession
from app.modules.devices.models import Device
root=a.root if a.installed else Path(__file__).resolve().parents[1]/'payload'
base=root/'backend/app/modules/agent_runtime'
def load(name):
    full='app.modules.agent_runtime.'+name;spec=importlib.util.spec_from_file_location(full,base/(name+'.py'));m=importlib.util.module_from_spec(spec);sys.modules[full]=m;spec.loader.exec_module(m);return m
binding=load('login_binding');proof=load('work_proof');renewal=load('renewal')
SECRET='test-only-synthetic-key-'+'z'*32
class RenewalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now=datetime.now(timezone.utc);self.workspace,self.device,self.user,self.employee,self.login=[uuid.uuid4() for _ in range(5)]
        self.row=NS(id=uuid.uuid4(),user_id=self.user,employee_id=self.employee,state='active',client_session_id=binding.lease_key(self.login,self.device,'tab'),started_at=self.now-timedelta(hours=12),last_heartbeat_at=self.now-timedelta(seconds=5))
        self.receipt=renewal.issue_receipt(self.row,self.workspace,self.device,self.now,SECRET)
    def check(self,receipt=None,workspace=None,device=None,now=None,secret=SECRET):
        return renewal.verify_receipt(self.receipt if receipt is None else receipt,self.row,workspace or self.workspace,device or self.device,now or self.now,secret)
    def test_twelve_hour_session(self): self.assertTrue(proof.work_fresh(self.row,self.now));self.assertTrue(self.check())
    def test_stale_work_never_revives(self): self.row.last_heartbeat_at=self.now-timedelta(seconds=91);self.assertFalse(proof.work_fresh(self.row,self.now));self.assertFalse(self.check())
    def test_future_work_rejected(self): self.row.started_at=self.now+timedelta(seconds=1);self.assertFalse(proof.work_fresh(self.row,self.now))
    def test_future_heartbeat_rejected(self): self.row.last_heartbeat_at=self.now+timedelta(seconds=1);self.assertFalse(proof.work_fresh(self.row,self.now))
    def test_receipt_expired(self): self.assertFalse(self.check(now=self.now+timedelta(seconds=26)))
    def test_receipt_future(self): self.assertFalse(self.check(now=self.now-timedelta(seconds=2)))
    def test_cross_workspace(self): self.assertFalse(self.check(workspace=uuid.uuid4()))
    def test_cross_device(self): self.assertFalse(self.check(device=uuid.uuid4()))
    def test_cross_employee(self): self.row.employee_id=uuid.uuid4();self.assertFalse(self.check())
    def test_cross_login(self): self.row.client_session_id=binding.lease_key(uuid.uuid4(),self.device,'tab');self.assertFalse(self.check())
    def test_consumed_row_version(self): self.row.last_heartbeat_at=self.now;self.assertFalse(self.check())
    def test_invalid_secret(self): self.assertFalse(self.check(secret='short'));self.assertFalse(self.check(secret='q'*32))
    def test_malformed(self):
        for bad in ['','0.abc','1.'+'é'*64,'1.'+'x'*64,'9'*100+'.'+'a'*64,self.receipt+'.x']:
            self.assertFalse(self.check(receipt=bad))
    async def native(self,eligible='eligible',assigned=None,grant=None):
        db=NS(scalar=AsyncMock(side_effect=[NS(employee_id=self.employee),self.row]),commit=AsyncMock())
        class Tenant:
            async def __aenter__(inner):return db
            async def __aexit__(inner,*args):pass
        tree=ast.parse((root/'backend/app/modules/devices/agent_router.py').read_text());fn=next(x for x in tree.body if isinstance(x,ast.AsyncFunctionDef) and x.name=='work_renewal_receipt');fn.decorator_list=[];fn.returns=None
        for arg in fn.args.args:arg.annotation=None
        ns=dict(tenant_session=lambda *args,**kw:Tenant(),datetime=NS(now=lambda tz:self.now),timezone=timezone,select=select,Device=Device,AgentRuntimeSession=AgentRuntimeSession,current_eligibility=AsyncMock(return_value=(eligible,assigned or self.device,grant or self.now-timedelta(hours=13))),belongs_to_assignment=binding.belongs_to_assignment,work_fresh=proof.work_fresh,utc=proof.utc,issue_receipt=renewal.issue_receipt,signing_secret=lambda:SECRET,HTTPException=HTTPException)
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'native_receipt','exec'),ns)
        auth=NS(database_name='synthetic',cluster_key='synthetic',device_id=uuid.uuid4(),device_uuid=self.device,workspace_id=self.workspace)
        try:return await ns[fn.name](NS(challenge_id=self.row.id),auth)
        finally:db.commit.assert_not_awaited()
    async def test_native_read_only_receipt(self): self.assertTrue(self.check(receipt=(await self.native())['receipt']))
    async def test_native_ended_row_rejected(self):
        self.row.state='ended'
        with self.assertRaises(HTTPException):await self.native()
    async def test_native_stale_rejected(self):
        self.row.last_heartbeat_at=self.now-timedelta(seconds=91)
        with self.assertRaises(HTTPException):await self.native()
    async def test_native_consent_revoked_rejected(self):
        with self.assertRaises(HTTPException):await self.native(eligible='consent_required')
    async def test_native_new_consent_rejected(self):
        with self.assertRaises(HTTPException):await self.native(grant=self.now)
    async def test_native_wrong_assignment_rejected(self):
        with self.assertRaises(HTTPException):await self.native(assigned=uuid.uuid4())
    def test_no_absolute_cutoff_in_runtime_paths(self):
        for f in [base/'authorization.py',base/'work_status.py',base/'work_proof.py',root/'backend/app/modules/devices/component_health.py']:
            text=f.read_text();self.assertNotIn('MAX_WORK_SECONDS',text);self.assertNotIn("interval '30 minutes'",text)
if __name__=='__main__':unittest.main(verbosity=2)
