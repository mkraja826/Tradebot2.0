import test_gold_v2_mark_end_to_end as lifecycle
from recover_trading.gold_v21_scoring import VERSION
from recover_trading.gold_v2_controller import outstanding


class AdaptiveLifecycleTests(lifecycle.MarkLifecycleTests):
    """Run the existing real controller/journal lifecycle with simulated broker I/O."""
    def reopen(self):
        super().reopen()
        self.controller.adaptive_entry=True
        self.loop.adaptive_entry=True

    def signal(self,demo,ref,stamp,**kwargs):
        result=super().signal(demo,ref,stamp)
        result["mark_report"]["candidates"][0]["family"]="mark_trend_pullback"
        result["mark_report"].update(entry_policy=VERSION,
            features={900:{"direction":0},3600:{"direction":0}})
        return result

    def test_scoring_is_durable_before_submission(self):
        self.cycle()
        state=outstanding(self.episodes)[0][1]
        self.assertEqual(state["signal_provenance"]["entry_scoring"]["version"],VERSION)
        self.assertEqual(state["signal_provenance"]["entry_scoring"]["allocation_fraction"],"0.10")
        self.reopen()
        self.assertEqual(outstanding(self.episodes)[0][1]["signal_provenance"]["entry_scoring"]["version"],VERSION)
