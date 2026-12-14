"""Offline checks for V2.3 namespace provisioning; no operational host writes."""
import hashlib,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
import gold_v23_namespace_provision as n

ROOT=Path(__file__).resolve().parents[1]
class ProvisionTests(unittest.TestCase):
    def config(self):
        model=json.loads((ROOT/'research/gold_v23/release_config.example.json').read_bytes())['model']
        return dict(version='gold-v23-operational.1',environment='delta_india_demo',symbol='XAUTUSD',account_id='12345',product_id=777,model=model)
    def test_digest(self):
        cfg=self.config();p=dict(version=4,operating_configuration=cfg,configuration_sha256=hashlib.sha256(n.canonical(cfg)).hexdigest())
        self.assertEqual(n.configuration(p),n.canonical(cfg))
        p['configuration_sha256']='0'*64
        with self.assertRaises(ValueError):n.configuration(p)
    def test_modes_validation(self):
        modes={k:'enabled' for k in n.FAMILIES}
        self.assertEqual(n.validate_modes(dict(revision=3,modes=modes)),modes)
        for invalid in ({},dict(modes,extra='enabled'),dict(modes,mark_trend_pullback='unknown')):
            with self.assertRaises(ValueError):n.validate_modes(dict(revision=3,modes=invalid))
    def test_four_databases_preserve_modes_and_refuse_reinitialization(self):
        modes={k:'enabled' for k in n.FAMILIES};modes['mark_vwap_mean_reversion']='shadow';modes['mark_structure_breakout']='disabled'
        with tempfile.TemporaryDirectory() as tmp:
            args=[sys.executable,'-I','-B','-c',n.INIT,str(ROOT),tmp]
            payload=n.canonical(dict(configuration=self.config(),modes=modes))
            p=subprocess.run(args,input=payload,capture_output=True,check=True)
            state=json.loads(p.stdout)
            self.assertEqual({k:v['mode'] for k,v in state['settings'].items()},modes)
            n.verify_files(Path(tmp),SimpleNamespace(pw_uid=os.getuid(),pw_gid=os.getgid()))
            hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(tmp).iterdir()}
            again=subprocess.run(args,input=payload,capture_output=True)
            self.assertNotEqual(again.returncode,0)
            self.assertEqual(hashes,{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(tmp).iterdir()})


class ReuseTests(unittest.TestCase):
    config=ProvisionTests.config
    def setUp(self):
        from unittest.mock import patch
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.data=Path(self.tmp.name)
        self.data.chmod(0o700)
        self.owner=SimpleNamespace(pw_uid=os.getuid(),pw_gid=os.getgid())
        self.cfg=self.config()
        self.policy=dict(version=4,commit='2'*40,operating_configuration=self.cfg,
            configuration_sha256=hashlib.sha256(n.canonical(self.cfg)).hexdigest())
        self.previous=dict(self.policy,commit='1'*40)
        modes={k:'enabled' for k in n.FAMILIES};modes['mark_vwap_mean_reversion']='shadow'
        subprocess.run([sys.executable,'-I','-B','-c',n.INIT,str(ROOT),str(self.data)],
            input=n.canonical(dict(configuration=self.cfg,modes=modes)),capture_output=True,check=True)
        def run_child(script,args,owner,*,payload=None):
            return json.loads(subprocess.run([sys.executable,'-I','-B','-c',script,*map(str,args)],
                input=payload,capture_output=True,check=True).stdout)
        for name,value in dict(DATA=self.data,root_directory=lambda p:None,
                verify_config_access=lambda p:None,acl_snapshot=lambda owner:['fixture'],
                child=run_child).items():
            patcher=patch.object(n,name,value);patcher.start();self.addCleanup(patcher.stop)
        patcher=patch.object(n.pwd,'getpwnam',return_value=self.owner)
        patcher.start();self.addCleanup(patcher.stop)
    def inventory(self):
        return {p.name:(p.stat().st_ino,hashlib.sha256(p.read_bytes()).hexdigest())
                for p in self.data.iterdir()}
    def review(self):
        return n.reuse_plan(self.policy,self.previous,ROOT)
    def test_existing_settings_and_database_bytes_preserved(self):
        before=self.inventory()
        plan=self.review()
        self.assertEqual(plan['mode'],'reuse_existing')
        self.assertEqual(set(plan['database_names']),set(n.NAMES))
        self.assertIn('v23-learning-operational.sqlite',plan['database_identities'])
        self.assertEqual(plan['settings']['revision'],0)
        self.assertEqual(plan['modes']['mark_vwap_mean_reversion'],'shadow')
        with tempfile.TemporaryDirectory() as record:
            n.preserve_existing(self.policy,self.previous,ROOT,plan,Path(record))
            self.assertEqual(json.loads((Path(record)/'v23-namespace-reuse.json').read_bytes()),plan)
        self.assertEqual(before,self.inventory())
    def test_wrong_configuration_and_database_scope_rejected(self):
        self.previous=dict(self.previous,configuration_sha256='0'*64)
        with self.assertRaises(ValueError):self.review()
        self.previous=dict(self.policy,commit='1'*40)
        cfg=dict(self.cfg,account_id='54321')
        self.policy=dict(self.policy,operating_configuration=cfg,
            configuration_sha256=hashlib.sha256(n.canonical(cfg)).hexdigest())
        self.previous=dict(self.policy,commit='1'*40)
        with self.assertRaises(subprocess.CalledProcessError):self.review()
    def test_changed_review_never_writes_preservation_receipt(self):
        plan=self.review();plan['settings']['revision']=99
        before=self.inventory()
        with tempfile.TemporaryDirectory() as record:
            with self.assertRaisesRegex(PermissionError,'changed after review'):
                n.preserve_existing(self.policy,self.previous,ROOT,plan,Path(record))
            self.assertEqual(list(Path(record).iterdir()),[])
        self.assertEqual(before,self.inventory())
    def test_unexpected_database_file_rejected(self):
        (self.data/'unexpected.sqlite').touch()
        with self.assertRaisesRegex(ValueError,'unexpected V2.3 namespace contents'):self.review()

    def test_learning_scope_rejected_without_modification(self):
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(self.data/'v23-learning-operational.sqlite')) as db,db:
            db.execute("UPDATE scope SET account='99999' WHERE id=1")
        before=self.inventory()
        with self.assertRaises(subprocess.CalledProcessError):self.review()
        self.assertEqual(before,self.inventory())

    def test_learning_schema_rejected_without_modification(self):
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(self.data/'v23-learning-operational.sqlite')) as db,db:
            db.execute("PRAGMA user_version=99")
        before=self.inventory()
        with self.assertRaises(subprocess.CalledProcessError):self.review()
        self.assertEqual(before,self.inventory())
