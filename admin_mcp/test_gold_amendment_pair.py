import json,pathlib,shutil,tempfile,unittest
from types import SimpleNamespace
from unittest.mock import patch
from gold_release_registry import Registry
from gold_release_switch import release_name
from gold_control_backend import RuntimeAdapter

from gold_amendment_fixture import fixture_root
HERE=fixture_root()
P=json.loads((HERE/"gold-amendment-policy.candidate.json").read_text())
class PairTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.temp.name)
        self.releases=self.root/"releases";self.base=self.releases/P["base_release"]
        self.candidate=self.releases/release_name(P["commit"])
        self.stage=self.root/"review"/P["commit"]/"package"
        shutil.copytree(HERE/"fixture/base",self.base)
        shutil.copytree(HERE/"fixture/candidate",self.candidate)
        shutil.copytree(HERE/"fixture/candidate",self.stage)
        registry=self.root/"gold-release-registry";registry.mkdir()
        (registry/(P["commit"]+".json")).write_text(json.dumps({k:P[k] for k in ("commit","manifest_sha256","base_manifest_sha256")}))
        policy=self.root/"policy.json";policy.write_text(json.dumps(P))
        self.registry=Registry(self.root,policy,self.releases,self.stage.parent.parent,
            trust=lambda p:p,directory=lambda p:p,admin_binding_policy=self.root/"absent.json")
        self.adapter=SimpleNamespace(runtime=SimpleNamespace(releases=self.releases),
            registry=self.registry,commit=P["commit"],manifest=P["manifest_sha256"],
            release_trust=lambda p:p,release_directory=lambda p:p)
        self.adapter.release_report=lambda:RuntimeAdapter.release_report(self.adapter)
    def tearDown(self):self.temp.cleanup()
    def preflight(self):
        return RuntimeAdapter.amendment_pair_preflight(self.adapter,P)
    def test_exact_pair(self):
        with patch("gold_release_registry.admin_envelope_verified",return_value=True):
            r=self.preflight()
        self.assertEqual((r["baseline_files"],r["candidate_files"]),(165,166))
        self.assertEqual(r["prior_release"],P["base_release"])
        self.assertTrue(r["journal_compatible"])
        self.assertFalse(r["deployment_authorized"])
        self.assertEqual(r["execution_effect"],"none")
    def test_unsigned_rejected(self):
        with self.assertRaises(PermissionError):self.preflight()
    def test_tampered_installed_target(self):
        (self.candidate/"recover_trading/broker.py").write_text("bad")
        with patch("gold_release_registry.admin_envelope_verified",return_value=True):
            with self.assertRaises(ValueError):self.preflight()
    def test_tampered_prior(self):
        (self.base/"recover_trading/gold_v2_episode.py").write_text("bad")
        with patch("gold_release_registry.admin_envelope_verified",return_value=True):
            with self.assertRaises(ValueError):self.preflight()
    def test_missing_target(self):
        (self.candidate/"management-amendment-manifest.json").unlink()
        with patch("gold_release_registry.admin_envelope_verified",return_value=True):
            with self.assertRaises(FileNotFoundError):self.preflight()
    def test_unlisted_target(self):
        (self.candidate/"extra.py").write_text("bad")
        with patch("gold_release_registry.admin_envelope_verified",return_value=True):
            with self.assertRaises(ValueError):self.preflight()
    def test_unsigned_registry_record_missing(self):
        (self.root/"gold-release-registry"/(P["commit"]+".json")).unlink()
        with patch("gold_release_registry.admin_envelope_verified",return_value=True):
            with self.assertRaises(PermissionError):self.preflight()
