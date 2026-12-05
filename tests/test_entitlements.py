import ast
import asyncio
import importlib.util
import io
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from enum import StrEnum

ROOT = Path(__file__).resolve().parents[1]
B = ROOT/'payload/backend/app/modules/billing'

def load(name, file):
    spec = importlib.util.spec_from_file_location(name, file)
    m = importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m

p = load('purchased_devices_under_test', B/'purchased_devices.py')
policy = load('payment_policy_under_test', B/'payment_policy.py')

class Plan(StrEnum):
    FREE='free'; STARTER='starter'; PROFESSIONAL='professional'; BUSINESS='business'
class Status(StrEnum):
    NONE='none'; ACTIVE='active'; TRIALING='trialing'; UNPAID='unpaid'; CANCELED='canceled'
class Provider(StrEnum):
    STRIPE='stripe'

STANDARD=[('starter','price_standard'),('business','price_business')]
CUSTOM=json.dumps({'price_custom':{'plan':'business','devices':500},'price_small':{'plan':'business','devices':100}})

def item(price='price_custom',quantity=1):
    return {'quantity':quantity,'price':{'id':price,'billing_scheme':'per_unit','unit_amount':10000,'recurring':{'interval':'month','interval_count':1,'usage_type':'licensed'}}}

def sub(**kwargs):
    return NS(**({'purchased_device_limit':500,'plan_code':Plan.BUSINESS,'provider':Provider.STRIPE,'provider_subscription_id':'sub_test','status':Status.ACTIVE,'current_period_end':datetime.now(timezone.utc)+timedelta(days=1)}|kwargs))

def extract(file,name,env):
    tree=ast.parse(file.read_text(encoding='utf-8-sig'))
    fn=next(x for x in tree.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef)) and x.name==name)
    exec(compile(ast.Module(body=[fn],type_ignores=[]),str(file),'exec'),env);return env[name]

class Tests(unittest.TestCase):
    def test_default_bundles(self): self.assertIsNone(p.verified_bundle(item('price_standard'),p.price_bundles(STANDARD,'{}')).devices)
    def test_custom_bundles(self):
        bundles=p.price_bundles(STANDARD,CUSTOM)
        self.assertEqual(p.verified_bundle(item(),bundles).devices,500)
        self.assertEqual(p.verified_bundle(item('price_small'),bundles).devices,100)
    def test_duplicate_standard(self):
        with self.assertRaises(ValueError):p.price_bundles(STANDARD+STANDARD,'{}')
    def test_custom_overlap(self):
        with self.assertRaises(ValueError):p.price_bundles(STANDARD,'{"price_standard":{"plan":"business","devices":500}}')
    def test_invalid_grants(self):
        for x in (True,0,-1,1000001,5.5,'500'):
            with self.subTest(x=x),self.assertRaises(ValueError):p.price_bundles(STANDARD,json.dumps({'price_x':{'plan':'business','devices':x}}))
    def test_duplicate_json(self):
        with self.assertRaises(ValueError):p.price_bundles(STANDARD,'{"price_x":{"plan":"business","devices":500,"devices":100}}')
    def test_invalid_plan(self):
        with self.assertRaises(ValueError):p.price_bundles(STANDARD,'{"price_x":{"plan":"free","devices":500}}')
    def test_unmapped_price(self):
        with self.assertRaises(ValueError):p.verified_bundle(item('price_unknown'),p.price_bundles(STANDARD,CUSTOM))
    def test_quantity(self):
        for q in (None,True,0,2,'1'):
            with self.subTest(q=q),self.assertRaises(ValueError):p.verified_bundle(item(quantity=q),p.price_bundles(STANDARD,CUSTOM))
    def test_metered_and_free_rejected(self):
        for price_change in ({'unit_amount':0},{'billing_scheme':'tiered'},{'recurring':{'usage_type':'metered'}},{'transform_quantity':{'divide_by':10}}):
            i=item();i['price'].update(price_change)
            with self.subTest(price_change=price_change),self.assertRaises(ValueError):p.verified_bundle(i,p.price_bundles(STANDARD,CUSTOM))
    def test_resolution(self):
        self.assertEqual(p.resolved_device_limit(sub(),250),500)
        self.assertEqual(p.resolved_device_limit(sub(purchased_device_limit=None),250),250)
        self.assertIsNone(p.resolved_device_limit(None,None))
    def test_trial_and_invalid_stored_grant(self):
        for change in ({'provider_subscription_id':None},{'provider':'none'},{'plan_code':Plan.FREE},{'purchased_device_limit':0}):
            with self.subTest(change=change),self.assertRaises(ValueError):p.resolved_device_limit(sub(**change),250)
    def test_cleanup_only(self):
        for path in ('stop','stop-workspace'):
            self.assertTrue(policy.workspace_cleanup_route('/api/v1/workspaces/{workspace_id}/agent-runtime/'+path,'POST'))
            self.assertFalse(policy.workspace_cleanup_route('/api/v1/workspaces/{workspace_id}/agent-runtime/'+path,'GET'))
        for path in ('start','heartbeat','stop-workspace/extra'):
            self.assertFalse(policy.workspace_cleanup_route('/api/v1/workspaces/{workspace_id}/agent-runtime/'+path,'POST'))
    def test_source_wiring(self):
        for f in (B/'workspace_billing.py',B/'router.py',B/'device_allocations.py',B/'payments_router.py',ROOT/'payload/backend/app/modules/devices/capacity_router.py'):
            self.assertIn('account_device_entitlement',f.read_text())
        for f in ('repository.py','subscription_service.py'):
            self.assertIn('subscription.purchased_device_limit = None',(B/f).read_text())
    def test_migration_sql(self):
        import sqlalchemy as sa
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        m=load('purchased_migration_test',ROOT/'payload/backend/migrations/control/versions/wfos_purchased_devices_01.py')
        out=io.StringIO();ctx=MigrationContext.configure(dialect_name='postgresql',opts={'as_sql':True,'output_buffer':out})
        with Operations.context(ctx):m.upgrade()
        sql=out.getvalue().lower();self.assertIn('add column purchased_device_limit integer',sql);self.assertIn('check (purchased_device_limit is null or purchased_device_limit between 1 and 1000000)',sql)
        self.assertNotIn('drop ',sql)
    def test_entitlement_real_function(self):
        from fastapi import HTTPException
        class Repo:
            async def get_subscription_for_user(self,db,*,user_id):return db.rows.get(user_id)
        async def exempt(db,owner_id):return owner_id=='exempt'
        f=extract(B/'workspace_billing.py','account_device_entitlement',dict(HTTPException=HTTPException,BillingRepository=Repo,is_billing_exempt=exempt,PlanCode=Plan,SubscriptionStatus=Status,effective_status=policy.effective_status,resolved_device_limit=p.resolved_device_limit,device_limit=lambda code:250))
        db=NS(rows={'a':sub(),'b':sub(purchased_device_limit=100),'expired':sub(current_period_end=datetime(2000,1,1,tzinfo=timezone.utc))})
        self.assertEqual(asyncio.run(f(db,'a')),(Plan.BUSINESS,Status.ACTIVE,False,500))
        self.assertEqual(asyncio.run(f(db,'b'))[-1],100)
        self.assertEqual(asyncio.run(f(db,'expired'))[1],Status.UNPAID)
        self.assertEqual(asyncio.run(f(db,'exempt')),(Plan.BUSINESS,Status.ACTIVE,True,None))
        self.assertEqual(asyncio.run(f(db,'missing')),(Plan.FREE,Status.NONE,False,None))
    def test_reconciliation_actual_function(self):
        from fastapi import HTTPException
        customer=NS(user_id='a',provider_customer_id='cus_a');local=sub(purchased_device_limit=250)
        remote={'id':'sub_test','customer':'cus_a','status':'active','items':{'data':[item()],'has_more':False},'current_period_start':1000,'current_period_end':2000,'created':1000}
        async def stripe_list(*args,**kwargs):return [remote]
        class Repo:
            async def ensure_subscription(self,*args,**kwargs):return local
        class DB:
            async def flush(self):pass
        f=extract(B/'payments_router.py','reconcile',dict(HTTPException=HTTPException,stripe_list=stripe_list,identifier=lambda v:v.get('id') if isinstance(v,dict) else v,price_id=lambda c,i:'price_standard' if c=='starter' and i=='month' else '',price_bundles=p.price_bundles,verified_bundle=p.verified_bundle,settings=NS(billing_custom_device_prices_json=CUSTOM),BillingRepository=Repo,BillingProvider=Provider,SubscriptionStatus=Status,PlanCode=Plan,date=lambda x:datetime.fromtimestamp(x,timezone.utc) if x else None))
        asyncio.run(f(DB(),customer));self.assertEqual(local.purchased_device_limit,500)
        remote['items']['data']=[item('price_small')];asyncio.run(f(DB(),customer));self.assertEqual(local.purchased_device_limit,100)
        remote['items']['data']=[item('price_standard')];asyncio.run(f(DB(),customer));self.assertIsNone(local.purchased_device_limit)
        remote['customer']='cus_other'
        with self.assertRaises(HTTPException):asyncio.run(f(DB(),customer))
        self.assertIsNone(local.purchased_device_limit)

if __name__=='__main__':unittest.main(verbosity=2)
