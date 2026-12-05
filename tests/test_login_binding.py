"""Exact helper + exact route bodies, synthetic dependencies; not live auth or PostgreSQL."""
import argparse, ast, importlib.util, sys, unittest
from pathlib import Path
from types import SimpleNamespace as NS
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from unittest.mock import AsyncMock
from fastapi import HTTPException
from sqlalchemy import select
p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--installed',action='store_true');a,rest=p.parse_known_args();sys.argv=[sys.argv[0],*rest]
sys.path.insert(0,str(a.root/'backend'))
from app.modules.agent_runtime.models import AgentRuntimeSession
from app.modules.agent_runtime.schemas import AgentRuntimeStartResponse, AgentRuntimeHeartbeatResponse
source=(a.root if a.installed else Path(__file__).resolve().parents[1]/'payload')/'backend/app/modules/agent_runtime'
spec=importlib.util.spec_from_file_location('binding',source/'login_binding.py');b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
sys.modules['app.modules.agent_runtime.login_binding']=b
pspec=importlib.util.spec_from_file_location('app.modules.agent_runtime.work_proof',source/'work_proof.py');proof=importlib.util.module_from_spec(pspec);pspec.loader.exec_module(proof)
sys.modules['app.modules.agent_runtime.work_proof']=proof
rspec=importlib.util.spec_from_file_location('app.modules.agent_runtime.renewal',source/'renewal.py');renewal=importlib.util.module_from_spec(rspec);rspec.loader.exec_module(renewal)
SECRET='synthetic-only-'+'x'*32
class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.user,self.login,self.device=uuid4(),uuid4(),uuid4();self.now=datetime.now(timezone.utc)
        self.row=NS(id=self.login,user_id=self.user,revoked_at=None,rotated_at=None,replaced_by_session_id=None,expires_at=self.now+timedelta(days=1))
        self.db=NS(get=AsyncMock(return_value=self.row),execute=AsyncMock(return_value=NS(scalars=lambda:NS(all=lambda:[]))))
        self.ctx=NS(actor_user_id=self.user,control_session=self.db)
        self.req=NS(headers={'authorization':'Bearer fake-test-token'})
        b.authenticate_access_token=lambda token:NS(user_id=self.user,session_id=self.login)
    async def verify(self):return await b.verified_login_root(self.req,self.ctx)
    async def rejected(self,code):
        with self.assertRaises(HTTPException) as cm:await self.verify()
        self.assertEqual(cm.exception.status_code,code)
    async def test_current_login(self):self.assertEqual(await self.verify(),self.login)
    async def test_revoked_login(self):self.row.revoked_at=self.now;await self.rejected(401)
    async def test_expired_login(self):self.row.expires_at=self.now-timedelta(seconds=1);await self.rejected(401)
    async def test_missing_row(self):self.db.get.return_value=None;await self.rejected(401)
    async def test_wrong_identity(self):self.ctx.actor_user_id=uuid4();await self.rejected(403)
    async def test_rotated_token_rejected(self):self.row.rotated_at=self.now;await self.rejected(401)
    async def test_missing_header(self):self.req.headers={};await self.rejected(401)
    def predecessor(self,**kwargs):
        values=dict(id=uuid4(),revoked_at=self.now,rotated_at=self.now,revoke_reason='refresh_rotation');values.update(kwargs);return NS(**values)
    async def test_rotation_lineage(self):
        prior=self.predecessor();self.db.execute.side_effect=[NS(scalars=lambda:NS(all=lambda:[prior])),NS(scalars=lambda:NS(all=lambda:[]))];self.assertEqual(await self.verify(),prior.id)
    async def test_ambiguous_history(self):
        rows=[self.predecessor(),self.predecessor()];self.db.execute.return_value=NS(scalars=lambda:NS(all=lambda:rows));await self.rejected(409)
    async def test_cycle(self):
        self.db.execute.return_value=NS(scalars=lambda:NS(all=lambda:[self.predecessor(id=self.login)]));await self.rejected(409)
    async def test_wrong_rotation_reason(self):
        self.db.execute.return_value=NS(scalars=lambda:NS(all=lambda:[self.predecessor(revoke_reason='logout')]));await self.rejected(409)
    def test_key_namespace(self):
        key=b.lease_key(self.login,self.device,'tab');self.assertEqual(len(key),91);self.assertTrue(b.belongs_to_login(key,self.login));self.assertTrue(b.belongs_to_assignment(key,self.device));self.assertFalse(b.belongs_to_login(key,uuid4()));self.assertFalse(b.belongs_to_assignment(key,uuid4()));self.assertNotEqual(key,b.lease_key(self.login,self.device,'tab2'))
    def route(self,name,ns):
        tree=ast.parse((source/'router.py').read_text(encoding='utf-8-sig'));fn=next(x for x in tree.body if isinstance(x,ast.AsyncFunctionDef) and x.name==name);fn.decorator_list=[]
        for arg in fn.args.args:arg.annotation=None
        fn.returns=None;exec(compile(ast.Module(body=[fn],type_ignores=[]),str(source/'router.py'),'exec'),ns);return ns[name]
    def heartbeat(self,key,assignment=None):
        row=NS(id=uuid4(),user_id=self.user,employee_id=uuid4(),client_session_id=key,state='active',started_at=self.now-timedelta(seconds=30),last_heartbeat_at=self.now-timedelta(seconds=10))
        self.ctx.tenant_session=NS(scalar=AsyncMock(return_value=row),commit=AsyncMock());eligibility=AsyncMock(return_value=('eligible',assignment or self.device,self.now-timedelta(minutes=10)))
        ns=dict(verified_login_root=AsyncMock(return_value=self.login),utc_now=lambda:self.now,select=select,AgentRuntimeSession=AgentRuntimeSession,RUNTIME_STATE_ACTIVE='active',RUNTIME_STATE_ENDED='ended',RUNTIME_STATE_EXPIRED='expired',belongs_to_login=b.belongs_to_login,belongs_to_assignment=b.belongs_to_assignment,HTTPException=HTTPException,status=NS(HTTP_410_GONE=410),current_eligibility=eligibility,as_utc=b.utc,timedelta=timedelta,OFFLINE_AFTER_SECONDS=90,HEARTBEAT_SECONDS=15,AgentRuntimeHeartbeatResponse=AgentRuntimeHeartbeatResponse,work_fresh=proof.work_fresh,lease_key=b.lease_key,normalize_client_session_id=lambda value:value,verify_receipt=renewal.verify_receipt,signing_secret=lambda:SECRET,fresh_assigned_device=AsyncMock(return_value=True))
        return row,self.route('heartbeat_agent_runtime',ns)
    async def test_heartbeat_wrong_login_no_mutation(self):
        row,route=self.heartbeat(b.lease_key(uuid4(),self.device,'tab'))
        with self.assertRaises(HTTPException) as cm:await route(uuid4(),NS(session_id=row.id,client_session_id="tab",native_receipt="synthetic"),self.req,self.ctx)
        self.assertEqual(cm.exception.status_code,410);self.assertEqual(row.state,'active');self.ctx.tenant_session.commit.assert_not_awaited()
    async def test_heartbeat_reassignment_ends_lease(self):
        row,route=self.heartbeat(b.lease_key(self.login,self.device,'tab'),uuid4())
        with self.assertRaises(HTTPException) as cm:await route(uuid4(),NS(session_id=row.id,client_session_id="tab",native_receipt="synthetic"),self.req,self.ctx)
        self.assertEqual(cm.exception.status_code,410);self.assertEqual(row.end_reason,'assignment_changed');self.ctx.tenant_session.commit.assert_awaited_once()
    async def test_heartbeat_correct_binding(self):
        row,route=self.heartbeat(b.lease_key(self.login,self.device,'tab'));workspace=uuid4();receipt=renewal.issue_receipt(row,workspace,self.device,self.now,SECRET)
        response=await route(workspace,NS(session_id=row.id,client_session_id="tab",native_receipt=receipt),self.req,self.ctx);self.assertTrue(response.active);self.assertEqual(row.last_heartbeat_at,self.now)
    async def test_invalid_receipt_never_renews(self):
        row,route=self.heartbeat(b.lease_key(self.login,self.device,'tab'));before=row.last_heartbeat_at
        with self.assertRaises(HTTPException) as cm: await route(uuid4(),NS(session_id=row.id,client_session_id="tab",native_receipt="invalid"),self.req,self.ctx)
        self.assertEqual(cm.exception.status_code,403);self.assertEqual(row.last_heartbeat_at,before);self.ctx.tenant_session.commit.assert_not_awaited()
    async def test_wrong_tab_with_valid_receipt_rejected(self):
        row,route=self.heartbeat(b.lease_key(self.login,self.device,'tab'));workspace=uuid4();receipt=renewal.issue_receipt(row,workspace,self.device,self.now,SECRET)
        with self.assertRaises(HTTPException): await route(workspace,NS(session_id=row.id,client_session_id="other",native_receipt=receipt),self.req,self.ctx)
        self.ctx.tenant_session.commit.assert_not_awaited()
    async def test_receipt_replay_rejected(self):
        row,route=self.heartbeat(b.lease_key(self.login,self.device,'tab'));workspace=uuid4();receipt=renewal.issue_receipt(row,workspace,self.device,self.now,SECRET);payload=NS(session_id=row.id,client_session_id="tab",native_receipt=receipt)
        await route(workspace,payload,self.req,self.ctx)
        with self.assertRaises(HTTPException): await route(workspace,payload,self.req,self.ctx)
        self.assertEqual(self.ctx.tenant_session.commit.await_count,1)
    async def test_start_rejects_before_tenant_access(self):
        reject=AsyncMock(side_effect=HTTPException(401,'revoked'));employee=AsyncMock();route=self.route('start_agent_runtime',dict(verified_login_root=reject,current_employee=employee));
        with self.assertRaises(HTTPException):await route(uuid4(),NS(client_session_id='test'),self.req,self.ctx)
        employee.assert_not_awaited()
if __name__=='__main__':unittest.main(verbosity=2)
