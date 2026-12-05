import sys, tempfile, unittest, pathlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import stage_source as s
class StageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=pathlib.Path(self.tmp.name).resolve()
        self.add('apps/web/package.json','{}'); self.add('backend/app/main.py','pass')
        self.add('agent/Test/Program.cs','class A {}\n'); self.add('backend/app/test.py','pass\n')
        self.add('agent/Test/appsettings.json','secret placeholder')
        self.m={'native':{'agent/Test/Program.cs':s.digest(b'class A {}\n')},'baseline':{'backend/app/test.py':s.digest(b'pass\n')},'projects':['agent/Test']}
    def tearDown(self): self.tmp.cleanup()
    def add(self,name,value):
        p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(value,encoding='utf-8')
    def test_normalized_hash(self): self.assertEqual(s.digest(b'\xef\xbb\xbfA\r\n'),s.digest(b'A\n'))
    def test_compatible(self): self.assertEqual(s.check(self.root,self.m),self.root)
    def test_drift(self):
        self.add('agent/Test/Program.cs','changed')
        with self.assertRaisesRegex(ValueError,'Source differs'):s.check(self.root,self.m)
    def test_missing(self):
        (self.root/'agent/Test/Program.cs').unlink()
        with self.assertRaisesRegex(ValueError,'Missing'):s.check(self.root,self.m)
    def test_extra_source(self):
        self.add('agent/Test/Other.cs','class B {}')
        with self.assertRaisesRegex(ValueError,'Unexpected'):s.check(self.root,self.m)
    def test_generated_ignored(self):
        self.add('agent/Test/obj/Generated.cs','class B {}');s.check(self.root,self.m)
    def test_stage_only_source(self):
        out=self.root/'artifacts/new';s.stage(self.root,out,self.m)
        self.assertTrue((out/'agent/Test/Program.cs').exists());self.assertFalse((out/'agent/Test/appsettings.json').exists())
        self.assertFalse((out/'backend/app/test.py').exists())
    def test_existing_stage_refused(self):
        out=self.root/'artifacts/new';out.mkdir(parents=True)
        with self.assertRaises(ValueError):s.stage(self.root,out,self.m)
    def test_outside_refused(self):
        with self.assertRaises(ValueError):s.stage(self.root,self.root/'other',self.m)
    def test_baseline_drift(self):
        self.add('backend/app/test.py','changed')
        with self.assertRaisesRegex(ValueError,'Source differs'):s.check(self.root,self.m)
if __name__=='__main__':unittest.main()
