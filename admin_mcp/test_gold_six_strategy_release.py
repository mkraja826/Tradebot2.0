"""Exact immutable package fixtures; no VM, account or installer calls."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from gold_release_registry import (SIX_STRATEGY_REVIEW_POLICY as POLICY,
    ADAPTIVE_SL_REVIEW_POLICY as PRIOR,VOLATILITY_ADVISORY_REVIEW_POLICY as SUCCESSOR,
    verify_adaptive_sl_package,validate_policy,blob)
from gold_reporting_session import reporting_origin

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('six_strategy_package_review',ROOT/'releases/gold-v22/package_review.py')
pack=importlib.util.module_from_spec(spec);spec.loader.exec_module(pack)

class SixStrategyReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tarfile
        cls.scratch=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.scratch.cleanup)
        cls.root=Path(cls.scratch.name)
        for key,commit in (('prior',PRIOR['commit']),('candidate',POLICY['commit']),('successor',SUCCESSOR['commit'])):
            out=cls.root/(key+'-archive');pack.build_operational(ROOT,out,commit=commit)
            target=cls.root/key;target.mkdir()
            with tarfile.open(out/'gold-v22-runtime.tar') as tar:
                for item in tar:
                    if not item.isfile():raise AssertionError('regular fixtures required')
                    dest=target/item.name;dest.parent.mkdir(parents=True,exist_ok=True)
                    dest.write_bytes(tar.extractfile(item).read())

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.candidate=Path(self.tmp.name)/'candidate';shutil.copytree(self.root/'candidate',self.candidate)

    def verify(self):
        return verify_adaptive_sl_package(self.root/'prior',self.candidate,POLICY,trust=lambda p:p)

    def test_complete_frozen_pair_and_provenance(self):
        raw,before,after=self.verify();self.assertEqual((before,after),(172,173))
        self.assertEqual(json.loads(raw)['candidate_source_commit'],POLICY['commit'])
        self.assertEqual(blob((self.candidate/'research/gold_v22/strategy_registry.py').read_bytes()),POLICY['patch_blobs']['research/gold_v22/strategy_registry.py'])
        binding=json.loads((ROOT/'admin_mcp/GOLD-REVIEW-BINDING.json').read_text())
        self.assertEqual(binding['gold_policy'],SUCCESSOR)
        self.assertEqual(SUCCESSOR['base_composite_commit'],POLICY['commit'])
        self.assertEqual(SUCCESSOR['base_manifest_sha256'],POLICY['manifest_sha256'])

    def test_reporting_origin_is_unchanged(self):
        self.assertEqual(reporting_origin(POLICY),reporting_origin(PRIOR))
        self.assertEqual(reporting_origin(SUCCESSOR),reporting_origin(POLICY))

    def test_complete_frozen_successor(self):
        raw,before,after=verify_adaptive_sl_package(self.root/'candidate',self.root/'successor',
            SUCCESSOR,trust=lambda p:p)
        self.assertEqual((before,after),(173,174))
        self.assertEqual(json.loads(raw)['candidate_source_commit'],SUCCESSOR['commit'])
        self.assertEqual(blob((self.root/'successor'/'research/gold_v22/strategy_registry.py').read_bytes()),
                         POLICY['patch_blobs']['research/gold_v22/strategy_registry.py'])

    def test_successor_unlisted_payload_is_rejected(self):
        target=Path(self.tmp.name)/'successor';shutil.copytree(self.root/'successor',target)
        (target/'tests/unlisted.py').write_text('pass')
        with self.assertRaises(ValueError):
            verify_adaptive_sl_package(self.root/'candidate',target,SUCCESSOR,trust=lambda p:p)

    def test_payload_tamper_is_rejected(self):
        (self.candidate/'recover_trading/gold_v21_scoring.py').write_bytes(b'not reviewed')
        with self.assertRaises(ValueError):self.verify()

    def test_unlisted_payload_is_rejected(self):
        (self.candidate/'tests/unlisted.py').write_text('pass')
        with self.assertRaises(ValueError):self.verify()

    def test_modified_profile_is_rejected(self):
        p=dict(POLICY,environment='production')
        with self.assertRaises((ValueError,PermissionError)):validate_policy(p,p['commit'],p['manifest_sha256'])

if __name__=='__main__':unittest.main()
