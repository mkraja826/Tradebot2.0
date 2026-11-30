"""Research-only aggregate decision diagnostics with bounded category keys."""
from collections import Counter
from btc_v2_research.weighted_entry import WEIGHTS

class WeightedQA:
    def __init__(self):
        self.counts=Counter()
        self.sums=Counter()
    def record(self,decision):
        self.counts["evaluations"]+=1
        side=decision.get("side",0)
        self.counts["long" if side==1 else "short" if side==-1 else "no_entry"]+=1
        reason=decision.get("reason")
        if reason not in ("candidate","regime_unavailable","no_regime_compatible_signal"):
            reason="other"
        self.counts["reason:"+reason]+=1
        w=decision.get("weighted",{})
        if w:
            self.counts["scored"]+=1
            for key in ("bullish","bearish","coverage"):
                self.sums[key]+=w[key]
            for name in WEIGHTS:
                detail=w.get("details",{}).get(name,{})
                status="available" if detail.get("status")=="available" else "unavailable"
                self.counts[name+":"+status]+=1
                for key in ("long_points","short_points"):
                    self.sums[name+":"+key]+=detail.get(key,0)
        for name in ("continuation","breakout_retest","sweep_reversal"):
            if name in decision.get("checks",{}):
                self.counts[name+(":pass" if decision["checks"][name] else ":fail")]+=1
        for key,allowed in (("trend",("bullish","bearish","range_or_weak")),("volatility",("low","normal","high"))):
            value=decision.get(key)
            self.counts[key+":"+(value if value in allowed else "unknown")]+=1
    def report(self):
        n=self.counts["scored"]
        return dict(counts=dict(self.counts),mean_scores={k:v/n for k,v in self.sums.items()} if n else {},execution_eligible=False)
