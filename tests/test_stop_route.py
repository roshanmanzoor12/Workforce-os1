"""Exercise exact route function body, with simulated tenant and relay dependencies.
Not a live FastAPI/authentication or PostgreSQL test.
"""
import argparse, ast, asyncio, types, unittest
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4
from datetime import datetime, timezone
import sys
p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--installed',action='store_true');a,rest=p.parse_known_args();sys.argv=[sys.argv[0],*rest]
root=a.root if a.installed else Path(__file__).resolve().parents[1]/'payload'
source=root/'backend/app/modules/agent_runtime/router.py'
tree=ast.parse(source.read_text(encoding='utf-8-sig'));fn=next(x for x in tree.body if isinstance(x,ast.AsyncFunctionDef) and x.name=='stop_workspace_runtime')
assert any(isinstance(x,ast.Call) and x.args and isinstance(x.args[0],ast.Constant) and x.args[0].value=='/stop-workspace' for x in fn.decorator_list)
assert [x.arg for x in fn.args.args]==['workspace_id','context']
fn.decorator_list=[]
for arg in fn.args.args:arg.annotation=None
class HTTPException(Exception):
    def __init__(self,status_code,detail):self.status_code=status_code;super().__init__(detail)
class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.calls=[];self.w=uuid4();self.u=uuid4();self.s=uuid4();self.now=datetime.now(timezone.utc)
        async def end(db, **kwargs):
            self.calls.append('end');self.assertIs(db,self.db);self.assertEqual(kwargs,dict(user_id=self.u,now=self.now,reason='employee_logout'));return [self.s]
        async def commit():self.calls.append('commit')
        async def revoke(w,s):self.calls.append('revoke');self.assertEqual((w,s),(str(self.w),str(self.s)))
        self.db=types.SimpleNamespace(commit=commit);self.context=types.SimpleNamespace(workspace_id=self.w,actor_user_id=self.u,tenant_session=self.db)
        self.ns=dict(end_user_monitoring=end,utc_now=lambda:self.now,revoke_native_frames=revoke,HTTPException=HTTPException)
        exec(compile(ast.Module(body=[fn],type_ignores=[]),str(source),'exec'),self.ns);self.route=self.ns['stop_workspace_runtime']
    async def test_actor_scoped_commit_before_frame_revoke(self):
        self.assertEqual(await self.route(self.w,self.context),dict(ended=True,ended_screen_sessions=1));self.assertEqual(self.calls,['end','commit','revoke'])
    async def test_mismatch_no_mutation(self):
        with self.assertRaises(HTTPException) as cm:await self.route(uuid4(),self.context)
        self.assertEqual(cm.exception.status_code,403);self.assertEqual(self.calls,[])
    async def test_failed_commit_never_reports_success_or_revokes_frames(self):
        self.db.commit=AsyncMock(side_effect=RuntimeError('synthetic commit failure'))
        with self.assertRaises(RuntimeError):await self.route(self.w,self.context)
        self.assertEqual(self.calls,['end'])
if __name__=='__main__':unittest.main(verbosity=2)
