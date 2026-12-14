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
    def test_three_databases_preserve_modes_and_refuse_reinitialization(self):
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
