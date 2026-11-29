import unittest
import sqlite3
import approval_intent as a

class TargetTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        a.initialize(self.db)
        self.rid,self.fp=a.create(self.db,{"operators":["alice"],"allowed_actions":["deploy_version"]},"alice","deploy_version",{"commit_sha":"a"*40})
    def test_bound_target(self):
        intent,_=a.load(self.db,self.rid,"alice")
        self.assertEqual((intent["repository"],intent["environment"],intent["mode"]),a.TARGET)
    def reject(self,key,value):
        intent,_=a.load(self.db,self.rid,"alice")
        intent[key]=value
        payload=a.canonical(intent)
        self.db.execute("UPDATE admin_intents SET payload=?,digest=?",(payload,a.digest(payload)))
        with self.assertRaises(ValueError): a.load(self.db,self.rid,"alice")
    def test_wrong_repository(self): self.reject("repository","other/repo")
    def test_wrong_environment(self): self.reject("environment","production")
    def test_real_mode(self): self.reject("mode","real")
    def test_legacy_version(self): self.reject("version",1)
