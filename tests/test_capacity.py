import importlib.util, pathlib, unittest
root=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('device_availability',root/'payload/backend/app/modules/billing/device_availability.py'); module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
class CapacityTests(unittest.TestCase):
    def capacity(self, **kwargs):
        args=dict(account_limit=30,counts={'a':10,'b':8},workspace_id='a',limits=None,active=True,exempt=False);args.update(kwargs);return module.workspace_availability(**args)
    def test_shared_30(self):
        self.assertEqual(self.capacity()['available_slots'],12)
    def test_shared_250(self):
        self.assertEqual(self.capacity(account_limit=250)['available_slots'],232)
    def test_workspace_full(self):
        self.assertFalse(self.capacity(limits={'a':10,'b':20})['can_enroll'])
    def test_workspace_available(self):
        self.assertEqual(self.capacity(limits={'a':15,'b':15})['available_slots'],5)
    def test_account_full(self):
        self.assertFalse(self.capacity(counts={'a':10,'b':20})['can_enroll'])
    def test_downgrade(self):
        self.assertEqual(self.capacity(limits={'a':20,'b':20})['available_slots'],0)
    def test_unallocated(self):
        self.assertFalse(self.capacity(limits={'b':20})['can_enroll'])
    def test_no_limit(self):
        self.assertFalse(self.capacity(account_limit=None)['can_enroll'])
    def test_inactive(self):
        self.assertEqual(self.capacity(active=False)['available_slots'],0)
    def test_exempt(self):
        self.assertIsNone(self.capacity(exempt=True)['licensed_slots'])
        self.assertTrue(self.capacity(exempt=True)['can_enroll'])
    def test_exempt_inactive(self):
        self.assertFalse(self.capacity(exempt=True,active=False)['can_enroll'])
    def test_unknown_workspace(self):
        with self.assertRaises(ValueError):self.capacity(workspace_id='missing')
if __name__=='__main__':unittest.main(verbosity=2)
