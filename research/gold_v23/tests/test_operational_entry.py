"""Release entry configuration/identity and read-only preflight regressions."""
import unittest,json,tempfile,hashlib,sys
from pathlib import Path
from dataclasses import asdict,replace
from unittest.mock import patch
from research.gold_v23 import operational_entry as entry
from research.gold_v23.release_runtime import load_config
from research.gold_v23.release_candidate import ROOT
import test_live_market as market

class EntryTests(unittest.TestCase):
    setUp=market.MarketTests.setUp
    archive=market.MarketTests.archive
    collector_flat=market.MarketTests.collector_flat
    def configuration(self):
        model=asdict(replace(self.config,history_bars=720))
        return dict(version=entry.VERSION,environment='delta_india_demo',symbol='XAUTUSD',
            account_id=self.scope.account_id,product_id=self.scope.product_id,model=model)
    def test_explicit_model_demo_scope_and_twenty_leverage(self):
        d=self.configuration();s,c=entry.config_value(d)
        self.assertEqual(s,self.scope);self.assertEqual(c.leverage,20)
        for bad in (d|dict(environment='production'),d|dict(symbol='BTCUSD'),d|dict(account_id='26679287'),
            d|dict(api_secret='test-not-a-real-secret'),d|dict(model=d['model']|dict(leverage=10)),
            d|dict(model=d['model']|dict(history_bars=64))):
            with self.assertRaises(ValueError):entry.config_value(bad)
    def test_preflight_is_exchange_read_only_and_never_mutates_journals(self):
        before=self.j.path.read_bytes();settings=self.registry.path.read_bytes()
        x=entry.preflight(self.j,self.feed,self.collector,{'test_identity':True})
        self.assertTrue(x['broker_snapshot_verified']);self.assertTrue(x['position_flat'])
        self.assertEqual(x['execution_effect'],'none')
        self.assertEqual(before,self.j.path.read_bytes());self.assertEqual(settings,self.registry.path.read_bytes())
        self.assertTrue(all(c[0]=='GET' for c in self.calls))
    def test_nonexistent_namespace_is_not_initialized(self):
        p=self.root/'never-create'
        with patch.object(entry,'DATA_ROOT',p):
            with self.assertRaises(ValueError):entry.existing_namespace(p,self.scope)
        self.assertFalse(p.exists())
    def test_manifest_and_configuration_digests_fail_before_source_claim(self):
        root=self.root/'package';root.mkdir()
        (root/entry.MANIFEST_NAME).write_bytes(b'{}')
        # Disposable file reader; no production authorization asserted by tests.
        with patch.object(entry,'protected_file',side_effect=lambda p,n:Path(p).read_bytes()):
            with self.assertRaises(ValueError):entry.verify_runtime(root,b'{}',commit='a'*40,manifest_sha256='0'*64)
            with self.assertRaises(ValueError):entry.verify_runtime(root,b'{}',commit='a'*40,manifest_sha256=hashlib.sha256(b'{}').hexdigest())
    def test_untrusted_configuration_never_constructs_a_runtime(self):
        with patch.object(entry,'protected_file',side_effect=PermissionError('fixture protected source unavailable')):
            with patch.object(entry,'existing_namespace') as runtime:
                self.assertEqual(entry.main(['--preflight','--entry-gate-commit','a'*40,'--entry-gate-manifest','b'*64]),1)
                runtime.assert_not_called()

    def test_status_publication_preserves_journals_and_reports_true_source_identity(self):
        import contextlib,io
        status=self.root/'mark_execution_status.json';before=self.j.path.read_bytes()
        event=dict(status='market_read_retry',observed_at=self.b.now,execution_enabled=True,warnings=[{'code':'retry'}],
            release_identity={'source_commit':'a'*40,'loaded_source_verified':True},execution_effect='none')
        with patch.object(entry,'STATUS_PATH',status),contextlib.redirect_stdout(io.StringIO()):entry.publish_status(event)
        d=json.loads(status.read_bytes())
        self.assertEqual(d['version'],entry.VERSION);self.assertEqual(d['controller']['status'],'market_read_retry')
        self.assertEqual(d['release_identity'],event['release_identity']);self.assertEqual(self.j.path.read_bytes(),before)

    def test_existing_decimal_allocation_accepts_exact_twenty_percent_only(self):
        from decimal import Decimal
        from types import ModuleType
        from contextlib import ExitStack,redirect_stdout
        import io
        cfg=self.configuration();cfg['model']['margin_fraction']=.2
        runtime_config=ModuleType('recover_trading.gold_v2_runtime')
        runtime_config.config=lambda env:(self.scope.account_id,'98765','87654','fixture-key','fixture-secret',Decimal('0.20'))
        gate=ModuleType('recover_trading.gold_runtime_gate');gate.EntryGate=object
        with ExitStack() as stack:
            stack.enter_context(patch.dict(sys.modules,{'recover_trading.gold_v2_runtime':runtime_config,'recover_trading.gold_runtime_gate':gate}))
            stack.enter_context(patch.object(entry,'protected_file',side_effect=lambda *a:json.dumps(cfg).encode()))
            stack.enter_context(patch.object(entry,'verify_runtime',return_value={'fixture':'identity-tested-separately'}))
            stack.enter_context(patch.object(entry,'existing_namespace',return_value=(self.j,self.registry,None)))
            stack.enter_context(patch.object(sys.modules['recover_trading.broker'],'DeltaDemo',return_value=self.b))
            stack.enter_context(patch.object(entry,'LiveMarket'));stack.enter_context(patch.object(entry,'Collector'))
            preflight=stack.enter_context(patch.object(entry,'preflight',return_value={'broker_snapshot_verified':True,'execution_effect':'none'}))
            stack.enter_context(redirect_stdout(io.StringIO()))
            args=['--preflight','--entry-gate-commit','a'*40,'--entry-gate-manifest','b'*64]
            self.assertEqual(entry.main(args),0)
            preflight.assert_called_once();preflight.reset_mock()
            cfg['model']['margin_fraction']=.21
            self.assertEqual(entry.main(args),1)
            preflight.assert_not_called()
