import unittest
from app.modules.occupation_policy.catalog import occupation_options
from app.modules.occupation_policy.classifier import classify, Rule

class PolicyTests(unittest.TestCase):
    def test_role_context(self):
        self.assertEqual(classify('website','youtube.com',[Rule('website','youtube.com','productive')]),'productive')
        self.assertEqual(classify('website','youtube.com',[Rule('website','youtube.com','neutral')]),'neutral')
    def test_unknown(self):
        self.assertEqual(classify('website','unknown.example',[]),'unclassified')
    def test_exact_domain(self):
        self.assertEqual(classify('website','fake-youtube.com',[Rule('website','youtube.com','productive')]),'unclassified')
    def test_conflict(self):
        self.assertEqual(classify('application','editor.exe',[Rule('application','editor.exe','productive'),Rule('application','editor.exe','prohibited')]),'unclassified')
    def test_url_rejected(self):
        with self.assertRaises(ValueError): classify('website','https://example.com/private',[])
    def test_catalog(self):
        options = occupation_options()
        self.assertEqual(options[-1]['label'],'Other')
        self.assertEqual(len({x['key'] for x in options}),len(options))
