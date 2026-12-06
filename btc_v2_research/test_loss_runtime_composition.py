"""Offline V3.2 composition and bootstrap acceptance."""
import hashlib
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from btc_v2_research import test_demo_engine as fixtures
from btc_v2_research.demo_activation import GRANT,GRANT_V32
from btc_v2_research.loss_runtime_composition import configure,reviewed_bootstrap
from btc_v2_research.loss_provisional_runtime import ProvisionalRuntime


class CompositionTests(unittest.TestCase):
    setUp=fixtures.EngineTests.setUp
    snapshot=fixtures.EngineTests.snapshot

    def compose(self):
        r=configure(self.engine,revision="a"*40,transport=self.venue,
                    evidence=fixtures.EVIDENCE,clock=lambda:self.now)
        self.assertIsInstance(r,ProvisionalRuntime)
        self.assertIs(self.engine.loss_execution.journal,self.journal)
        self.assertIs(self.engine.activation_provider.loss_execution,self.engine.loss_execution)
        self.assertIs(r.broker_history,self.engine.broker_history)
        self.assertEqual(self.engine.activation_provider.grant_path,GRANT_V32)
        self.assertNotEqual(GRANT,GRANT_V32)
        return r

    def test_default_unchanged_and_explicit_composition(self):
        self.assertIsNone(self.engine.loss_execution)
        r=self.compose()
        self.assertIsNone(r.checkpoint._checkpoint())
        self.assertIsNone(r.finalized_source)
        self.assertFalse(r.ready(self.snapshot(),0,self.now))

    def test_missing_grant_or_review_does_not_initialize(self):
        r=self.compose()
        with patch.object(self.engine.activation_provider,"active",return_value=False):
            self.assertEqual(reviewed_bootstrap(self.engine,self.snapshot(),now=self.now)["reason"],
                             "v32_grant_missing")
        with patch.object(self.engine.activation_provider,"active",return_value=True),patch(
            "btc_v2_research.loss_runtime_composition.secure_document",side_effect=PermissionError):
            self.assertEqual(reviewed_bootstrap(self.engine,self.snapshot(),now=self.now)["reason"],
                             "baseline_review_unavailable")
        self.assertIsNone(r.checkpoint._checkpoint())

    def test_revision_bound_flat_baseline_and_no_reset(self):
        r=self.compose()
        snap=self.snapshot();through=int(snap["captured_at"]*1_000_000)
        doc=dict(schema=1,revision="a"*40,account_sha256=hashlib.sha256(b"11").hexdigest(),
                 reviewed_through_us=through,reviewed_flat=True,prior_history_reconciled=True)
        self.journal.save_state("broker_history",dict(complete=True,account_verified=True,
             collection_started_us=through-1000,through_us=through))
        with patch.object(self.engine.activation_provider,"active",return_value=True),patch(
                "btc_v2_research.loss_runtime_composition.secure_document",return_value=doc),patch.object(
                r.broker_history,"sync",return_value={"current":True}):
            doc["revision"]="b"*40
            self.assertEqual(reviewed_bootstrap(self.engine,snap,now=self.now)["reason"],"baseline_review_invalid")
            doc["revision"]="a"*40
            self.assertEqual(reviewed_bootstrap(self.engine,snap,now=self.now)["status"],"initialized")
            self.assertEqual(reviewed_bootstrap(self.engine,snap,now=self.now)["status"],"already_initialized")
        self.assertEqual(r.checkpoint.recovery.recovery().last_sequence,0)

    def test_existing_position_cannot_initialize(self):
        r=self.compose()
        snap=self.snapshot();snap["positions"]=[{"size":13}]
        through=int(snap["captured_at"]*1_000_000)
        doc=dict(schema=1,revision="a"*40,account_sha256=hashlib.sha256(b"11").hexdigest(),
                 reviewed_through_us=through,reviewed_flat=True,prior_history_reconciled=True)
        with patch.object(self.engine.activation_provider,"active",return_value=True),patch(
                "btc_v2_research.loss_runtime_composition.secure_document",return_value=doc):
            self.assertEqual(reviewed_bootstrap(self.engine,snap,now=self.now)["reason"],"baseline_flat_unverified")
        self.assertIsNone(r.checkpoint._checkpoint())
        self.assertFalse(self.venue.calls)


if __name__=="__main__":
    unittest.main()
