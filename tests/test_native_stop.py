"""Exact endpoint body with real SQL on synthetic SQLite; no live device or relay."""
import argparse, ast, importlib.util, sys, unittest
from pathlib import Path
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from uuid import uuid4
from unittest.mock import AsyncMock
from sqlalchemy import create_engine, MetaData, Table, Column, select, update
from sqlalchemy.orm import Session
from fastapi import HTTPException
p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--installed',action='store_true');a,rest=p.parse_known_args();sys.argv=[sys.argv[0],*rest]
sys.path.insert(0,str(a.root.resolve()/'backend'))
from app.modules.agent_runtime.models import AgentRuntimeSession
from app.modules.employees.models import Employee
from app.modules.monitoring.models import MonitoringLiveSession
from app.modules.desktop_agent.models import DesktopAgentDevice
from app.modules.live_monitoring.models import LiveScreenSession
root=a.root if a.installed else Path(__file__).resolve().parents[1]/'payload'
base=root/'backend/app/modules/agent_runtime'
def load(name):
    full='app.modules.agent_runtime.'+name;spec=importlib.util.spec_from_file_location(full,base/(name+'.py'));m=importlib.util.module_from_spec(spec);sys.modules[full]=m;spec.loader.exec_module(m);return m
binding=load('login_binding');proof=load('work_proof')
source=root/'backend/app/modules/devices/agent_router.py'
fn=next(x for x in ast.parse(source.read_text()).body if isinstance(x,ast.AsyncFunctionDef) and x.name=='end_device_work_session')
fn.decorator_list=[]
for arg in fn.args.args:arg.annotation=None
# Replace imports only, to inject the synthetic relay and use real SQL models.
fn.body=[x for x in fn.body if not isinstance(x,(ast.Import,ast.ImportFrom))]
class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine=create_engine('sqlite:///:memory:');self.addCleanup(self.engine.dispose)
        meta=MetaData(); self.tables={}
        for model, names in {AgentRuntimeSession:'id user_id employee_id client_session_id state started_at last_heartbeat_at ended_at end_reason',Employee:'id',DesktopAgentDevice:'id installation_id employee_id user_id',MonitoringLiveSession:'id device_id status ended_at end_reason updated_at',LiveScreenSession:'id device_id employee_id status ended_at end_reason'}.items():
            self.tables[model]=Table(model.__table__.name,meta,*[Column(n,model.__table__.c[n].type,primary_key=n=='id') for n in names.split()])
        meta.create_all(self.engine);self.session=Session(self.engine);self.addCleanup(self.session.close)
        self.user,self.emp,self.device,self.desktop,self.other,self.other_emp,self.other_user,self.other_desktop,self.lease,self.workspace=[uuid4() for _ in range(10)]
        self.now=datetime.now(timezone.utc)
        self.put(Employee,id=self.emp);self.put(Employee,id=self.other_emp)
        self.put(DesktopAgentDevice,id=self.desktop,installation_id=self.device,employee_id=self.emp,user_id=self.user)
        self.put(DesktopAgentDevice,id=self.other_desktop,installation_id=self.other,employee_id=self.other_emp,user_id=self.other_user)
        self.put(AgentRuntimeSession,id=self.lease,employee_id=self.emp,user_id=self.user,client_session_id=binding.lease_key(uuid4(),self.device,'tab'),state='active',started_at=self.now,last_heartbeat_at=self.now)
        self.live=self.put(LiveScreenSession,device_id=self.desktop,employee_id=self.emp,status='active')
        self.old=self.put(MonitoringLiveSession,device_id=self.desktop,status='requested')
        self.unrelated=self.put(LiveScreenSession,device_id=self.other_desktop,employee_id=self.other_emp,status='active')
        self.same_device_wrong_employee=self.put(LiveScreenSession,device_id=self.desktop,employee_id=self.other_emp,status='active')
        self.session.commit();self.events=[]
        outer=self
        class Adapter:
            async def scalar(self,stmt):return outer.session.scalar(stmt)
            async def execute(self,stmt):return outer.session.execute(stmt)
            async def commit(self):outer.session.commit();outer.events.append('commit')
        self.db=Adapter()
        class Tenant:
            async def __aenter__(self):return outer.db
            async def __aexit__(self,*args):
                if args[0]:outer.session.rollback()
        async def revoke(w,s):self.events.append(('revoke',w,s))
        ns=dict(tenant_session=lambda *args,**kwargs:Tenant(),select=select,update=update,Employee=Employee,AgentRuntimeSession=AgentRuntimeSession,DesktopAgentDevice=DesktopAgentDevice,MonitoringLiveSession=MonitoringLiveSession,LiveScreenSession=LiveScreenSession,belongs_to_assignment=binding.belongs_to_assignment,PENDING=proof.PENDING,CONFIRMED=proof.CONFIRMED,datetime=datetime,timezone=timezone,HTTPException=HTTPException,revoke_native=revoke)
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'native_stop','exec'),ns);self.route=ns[fn.name]
    def put(self,m,**fields):
        fields.setdefault('id',uuid4());self.session.execute(self.tables[m].insert().values(**fields));return fields['id']
    def status(self,m,id,column='status'):
        t=self.tables[m];return self.session.scalar(select(t.c[column]).where(t.c.id==id))
    def set_state(self,state):
        t=self.tables[AgentRuntimeSession];self.session.execute(t.update().where(t.c.id==self.lease).values(state=state));self.session.commit()
    async def stop(self,id=None,device=None):
        return await self.route(NS(challenge_id=id or self.lease),NS(database_name='synthetic',cluster_key='synthetic',workspace_id=self.workspace,device_uuid=device or self.device))
    async def test_active_scope_and_commit_order(self):
        self.assertEqual(await self.stop(),{'ended':True});self.assertEqual(self.status(AgentRuntimeSession,self.lease,'state'),'ended');self.assertEqual(self.status(LiveScreenSession,self.live),'ended');self.assertEqual(self.status(MonitoringLiveSession,self.old),'ended');self.assertEqual(self.status(LiveScreenSession,self.unrelated),'active');self.assertEqual(self.status(LiveScreenSession,self.same_device_wrong_employee),'active');self.assertEqual(self.events,['commit',('revoke',str(self.workspace),str(self.live))])
    async def test_wrong_device(self):
        with self.assertRaises(HTTPException):await self.stop(device=self.other)
        self.assertEqual(self.status(AgentRuntimeSession,self.lease,'state'),'active');self.assertFalse(self.events)
    async def test_missing(self):
        with self.assertRaises(HTTPException):await self.stop(id=uuid4())
        self.assertFalse(self.events)
    async def test_pending(self):
        self.set_state(proof.PENDING);await self.stop();self.assertEqual(self.status(AgentRuntimeSession,self.lease,'state'),'ended');self.assertEqual(self.status(LiveScreenSession,self.live),'active')
    async def test_confirmed(self):
        self.set_state(proof.CONFIRMED);await self.stop();self.assertEqual(self.status(AgentRuntimeSession,self.lease,'state'),'ended');self.assertEqual(self.status(LiveScreenSession,self.live),'active')
    async def test_old_ended_grant_does_not_stop_new_screen(self):
        self.set_state('ended');await self.stop();self.assertEqual(self.status(LiveScreenSession,self.live),'active');self.assertEqual(self.events,['commit'])
    async def test_failed_commit_never_revokes(self):
        self.db.commit=AsyncMock(side_effect=RuntimeError('simulated failed commit'))
        with self.assertRaises(RuntimeError):await self.stop()
        self.assertFalse(self.events);self.assertEqual(self.status(AgentRuntimeSession,self.lease,'state'),'active')
    def test_native_control_wiring(self):
        text=(root/'WorkforceOS-AutoEnroll-Next/bridge/WorkSessionProof.cs').read_text()
        self.assertIn('current = null; // Cancel locally BEFORE',text);self.assertIn('if (!ReferenceEquals(current, grant)) return null;',text);self.assertIn('form.FormClosing',text);self.assertIn('shown.Task.WaitAsync',text);self.assertIn('end-work-session',text)
if __name__=='__main__':unittest.main(verbosity=2)
