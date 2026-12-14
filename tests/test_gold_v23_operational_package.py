"""Exact committed operational package; fixture configuration is not deployment."""
import unittest,tempfile,importlib.util,subprocess,json,hashlib,tarfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('existing_gold_builder',ROOT/'releases/gold-v22/package_review.py')
builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)

class OperationalPackageTests(unittest.TestCase):
    def configuration(self):
        from research.gold_v23.release_runtime import load_config
        from research.gold_v23.operational_entry import VERSION
        model=load_config(ROOT/'research/gold_v23/release_config.example.json')['model']
        return json.dumps(dict(version=VERSION,environment='delta_india_demo',symbol='XAUTUSD',account_id='12345',product_id=777,model=model),sort_keys=True,separators=(',',':')).encode()
    def test_deterministic_complete_committed_inventory_preserves_deployed_gold(self):
        with tempfile.TemporaryDirectory() as temp:
            a,b=Path(temp)/'a',Path(temp)/'b'
            first=builder.build_v23(ROOT,a,self.configuration());second=builder.build_v23(ROOT,b,self.configuration())
            self.assertEqual(first,second)
            self.assertEqual((a/'gold-v23-runtime.tar').read_bytes(),(b/'gold-v23-runtime.tar').read_bytes())
            manifest=json.loads((a/'gold-v23-runtime-manifest.json').read_bytes())
            prior=json.loads((ROOT/'releases/gold-v22/volatility-advisory-runtime-manifest.review.json').read_bytes())
            self.assertEqual({n:manifest['sha256'][n] for n in prior['sha256']},prior['sha256'])
            self.assertEqual(manifest['source_commit'],subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip())
            self.assertEqual(manifest['configuration_sha256'],hashlib.sha256(self.configuration()).hexdigest())
            with tarfile.open(a/'gold-v23-runtime.tar') as archive:
                members={m.name for m in archive if m.isfile()}
            self.assertEqual(members,set(manifest['sha256'])|{'gold-v23-runtime-manifest.json'})
            self.assertIn('research/gold_v23/operational_entry.py',members)
            self.assertFalse(any(n.endswith(('.sqlite','.env','.key')) for n in members))
            self.assertFalse(first['deployment_authorized'])
    def test_configuration_cannot_include_credentials_or_production_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            d=json.loads(self.configuration());d['api_secret']='fixture-only-no-real-secret'
            with self.assertRaises(ValueError):builder.build_v23(ROOT,Path(temp)/'a',json.dumps(d).encode())

    def test_default_operational_package_preserves_deployed_rollback_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            result=builder.build_operational(ROOT,Path(temp))
            self.assertEqual(result['gold_commit'],'f06fcbc5920dce1a34ddff94bbccb153be89ec6b')
            self.assertEqual(result['manifest_sha256'],'46662372c062b7142c5a708231a415c69e4b9bfa726191a2480029d45bf1ecd7')
            self.assertEqual(result['files'],174)
            self.assertFalse(result['deployment_authorized'])
