"""Run against installed source. Mocks only DB/auth; no live employee records."""
import asyncio, sys, unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from uuid import uuid4
sys.path.insert(0,str(Path(sys.argv.pop(1)).resolve()/'backend'))
from fastapi import Response
from app.modules.billing.plans import PlanCode
from app.modules.billing.enums import SubscriptionStatus
from app.modules.billing.workspace_billing import device_limit
from app.modules.devices import capacity_router as router
from app.config import settings
class InstalledContract(unittest.IsolatedAsyncioTestCase):
    async def test_owner_250_and_workspace_full(self):
        owner, workspace, other = uuid4(), uuid4(), uuid4()
        user=SimpleNamespace(id=uuid4())
        with patch.object(settings,'billing_advanced_device_limit',250), patch.object(router,'workspace_account',AsyncMock(return_value=owner)), patch.object(router,'workspace_status',AsyncMock(return_value={'billing_exempt':True,'restricted':False})), patch.object(router.AccountBillingService,'get_effective_subscription',AsyncMock(return_value=(PlanCode.BUSINESS,SubscriptionStatus.ACTIVE))), patch.object(router,'is_billing_exempt',AsyncMock(return_value=False)), patch.object(router,'count_devices_by_workspace',AsyncMock(return_value={str(workspace):{'registered':10},str(other):{'registered':1}})), patch.object(router,'stored_allocation',AsyncMock(return_value=(1,{str(workspace):10,str(other):240}))):
            response=Response(); result=await router.device_capacity(workspace,response,user,None)
            self.assertEqual(result.licensed_slots,250);self.assertEqual(result.available_slots,0);self.assertEqual(result.account_available_slots,239);self.assertFalse(result.can_enroll);self.assertFalse(result.billing_exempt);self.assertEqual(response.headers['cache-control'],'no-store')
    async def test_configurable_plan_limits(self):
        with patch.object(settings,'billing_starter_device_limit',30),patch.object(settings,'billing_professional_device_limit',250):
            self.assertEqual(device_limit(PlanCode.STARTER),30);self.assertEqual(device_limit(PlanCode.PROFESSIONAL),250)
if __name__=='__main__':unittest.main(verbosity=2)
