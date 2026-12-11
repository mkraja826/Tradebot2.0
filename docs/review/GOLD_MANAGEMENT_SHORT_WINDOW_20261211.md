# Gold V2.1 management-only correction — review payload

This is a review document for the exact composite VM runtime baseline, not a deployable Admin source change. Do not merge or deploy it as an Admin release. No strategy, entry or leverage changes. Independent review of the payload is required; separate Gold release package signing and verification remain required.

## Exact tested controller patch

```diff
--- a/recover_trading/gold_v2_mark_controller.py
+++ b/recover_trading/gold_v2_mark_controller.py
@@ -13,19 +13,22 @@
 def management_report(bars,as_of,*,signal_boundary=None):
     q=quality(bars,300,as_of)
     selected=bars
-    if (q=="historical_extreme_range_unverified" and len(bars)>MANAGEMENT_WINDOW_BARS
+    if (q=="historical_extreme_range_unverified"
             and type(signal_boundary) is int and signal_boundary%300==0):
-        recent=bars[-MANAGEMENT_WINDOW_BARS:]
         flags=anomalies(bars)
-        # Only use a fixed, independently valid recent window when all known
-        # anomalies precede it and the entire owned episode fits inside it.
-        # Do not truncate the history passed to episode reconciliation.
-        if (recent[0].ts<=signal_boundary<=recent[-1].ts
-                and flags and all(x["close_timestamp"]<recent[0].ts for x in flags)
-                and quality(recent,300,as_of)=="observed"
-                and not anomalies(recent)):
-            selected=recent
-            q="observed"
+        # Prefer the established 500-bar fallback. The shorter window
+        # is management-only; preserve original history for reconciliation.
+        for window in (MANAGEMENT_WINDOW_BARS,201):
+            if len(bars)<=window:
+                continue
+            recent=bars[-window:]
+            if (recent[0].ts<=signal_boundary<=recent[-1].ts
+                    and flags and all(x["close_timestamp"]<recent[0].ts for x in flags)
+                    and quality(recent,300,as_of)=="observed"
+                    and not anomalies(recent)):
+                selected=recent
+                q="observed"
+                break
     out={"symbol":"XAUTUSD","signal_source":MANAGEMENT_SOURCE,
             "as_of":as_of,"status":"observed" if q=="observed" else "data_unusable",
             "data_quality":q,"features":{300:features(selected)} if q=="observed" else {}}

```

## Exact added regression test

```python
import unittest
from dataclasses import replace
from recover_trading.gold_v2_engine import Bar
from recover_trading.gold_v2_mark_controller import management_report

class ShortManagementWindowTests(unittest.TestCase):
    def test_safety_matrix(self):
        end=1800000000
        bars=[Bar(end-(749-i)*300,3700+i*.05,3700+i*.05+.7,3700+i*.05-.7,3700+i*.05+.1,1) for i in range(750)]
        def inject(i):
            rows=list(bars)
            rows[i]=replace(rows[i],h=rows[i].h+30)
            return rows
        recent=end-9000
        cases=[
            ('clean',bars,end,recent,'observed',None),
            ('prefer_500',inject(100),end,recent,'observed',500),
            ('allow_201',inject(400),end,recent,'observed',201),
            ('episode_anomaly',inject(740),end,recent,'historical_extreme_range_unverified',None),
            ('old_episode',inject(400),end,bars[400].ts,'historical_extreme_range_unverified',None),
            ('invalid',bars[:400]+[replace(bars[400],l=-1)]+bars[401:],end,recent,'invalid_ohlcv',None),
            ('gap',bars[:400]+bars[401:],end,recent,'future_misaligned_or_gap',None),
            ('stale',bars,end+300,recent,'stale',None),
            ('latest',inject(749),end,recent,'extreme_range_unverified',None),
            ('no_boundary',inject(400),end,None,'historical_extreme_range_unverified',None),
            ('short_history',bars[-200:],end,recent,'insufficient_history',None),
        ]
        for name,rows,at,signal,want,window in cases:
            with self.subTest(case=name):
                r=management_report(rows,at,signal_boundary=signal)
                self.assertEqual((r['data_quality'],r.get('management_window',{}).get('bars')),(want,window))

```

## Evidence

VM review-evidence SHA-256: `faaadf1987d06d33f13a06d4d4eaa27a58747d909d36f31362b955ad0ee35f8f`.

```json
{
  "baseline_file_count": 165,
  "baseline_label": "gold-v21-consolidated-4422498a56fee8713768d7057044a57022b87a2a",
  "candidate_file_count": 166,
  "delta": {
    "recover_trading/gold_v2_mark_controller.py": {
      "after": "4dcde711f7c94376717ca4e1dae0efd4969dd08043c6864de8bb915920a22d15",
      "before": "26a0690c6cbfd4ad5db439518d2aa7682cef23ac766bf4a5b03a537da25a3faf"
    },
    "tests/test_gold_v21_management_short_window.py": {
      "after": "fe576252b96dbd4734d0b917f031263e1ecfc795f2dfa06de1a2799dc4ae2bd6",
      "before": null
    }
  },
  "limitations": [
    "composite baseline label not signed loaded-code verification",
    "actual historical replay tested prototype; integrated full regression passed",
    "three SQLite resource warnings",
    "requires independent review and exact signed Gold package verification"
  ],
  "regression_log_sha256": "e12e3d1abedaadc71a7b0cc9e3f5b2d8e47c01d7c331d208be1fd41070f395a2",
  "regression_receipt_job": "e0d4e061fe8b49d084c09f81ccba3058",
  "regression_tests": 426,
  "scope": "management-only fallback; no live changes or deployment authorization",
  "status": "unsigned_offline_review_only"
}
```
