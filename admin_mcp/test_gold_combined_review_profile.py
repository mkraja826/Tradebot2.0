"""Offline combined review profile, never register, sign or deploy."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from gold_amendment_fixture import fixture_root
from gold_release_registry import (COMBINED_REVIEW_POLICY, validate_policy,
                                  verify_amendment_package, sha, blob)

REVIEW=Path(__file__).resolve().parents[1]/'releases/gold-flat-history-diagnostic'

class CombinedReviewProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.base=self.root/'base'
        self.candidate=self.root/'candidate'
        shutil.copytree(fixture_root()/'fixture/base',self.base)
        shutil.copytree(fixture_root()/'fixture/candidate',self.candidate)
        self.policy=json.loads((REVIEW/'combined-policy.candidate.json').read_bytes())
        self.overlay=json.loads((REVIEW/'overlay.json').read_bytes())
        for change in self.overlay['overlay']:
            dest=self.candidate/change['path']
            self.assertEqual(blob(dest.read_bytes()),change['base_blob'])
            dest.write_bytes(change['source'].encode())
            self.assertEqual(blob(dest.read_bytes()),change['review_blob'])
        shutil.copyfile(REVIEW/'management-amendment-manifest.json',
                        self.candidate/'management-amendment-manifest.json')
    def verify(self, policy=None):
        p=self.policy if policy is None else policy
        return verify_amendment_package(self.base,self.candidate,p,trust=lambda path:path)
    def test_exact_pair_is_review_only(self):
        self.assertEqual(self.policy,COMBINED_REVIEW_POLICY)
        self.assertEqual(validate_policy(self.policy,self.policy['commit'],
                                         self.policy['manifest_sha256']),self.policy)
        raw,nold,nnew=self.verify()
        self.assertEqual((nold,nnew),(165,166))
        self.assertEqual(sha(raw),self.policy['manifest_sha256'])
        doc=json.loads(raw)
        self.assertFalse(doc['signature_verified'])
        self.assertFalse(doc['deployment_authorized'])
        self.assertEqual(doc['execution_effect'],'none')
        self.assertEqual(doc['review_evidence_sha256'],sha((REVIEW/'review-evidence.json').read_bytes()))
    def test_mutated_profile_rejected(self):
        for field in ('manifest_sha256','base_manifest_sha256','patch_blobs'):
            with self.subTest(field=field):
                p=copy.deepcopy(self.policy)
                if field=='patch_blobs':
                    p[field]['recover_trading/gold_v2_episode.py']='0'*40
                else:p[field]='0'*64
                with self.assertRaises(ValueError):
                    validate_policy(p,p['commit'],p['manifest_sha256'])
    def test_arbitrary_candidate_cannot_inherit_combined_paths(self):
        p=dict(self.policy,commit='a'*40)
        with self.assertRaises(ValueError):validate_policy(p,p['commit'],p['manifest_sha256'])
    def test_tampering_and_extra_file_rejected(self):
        path=self.candidate/'recover_trading/gold_v2_episode.py'
        original=path.read_bytes()
        path.write_bytes(original+b'\n# altered\n')
        with self.assertRaises(ValueError):self.verify()
        path.write_bytes(original)
        (self.candidate/'extra.py').write_text('pass\n')
        with self.assertRaises(ValueError):self.verify()
    def test_prior_inventory_tampering_rejected(self):
        path=self.base/'recover_trading/gold_v2_episode.py'
        path.write_bytes(path.read_bytes()+b'\n# altered\n')
        with self.assertRaises(ValueError):self.verify()
