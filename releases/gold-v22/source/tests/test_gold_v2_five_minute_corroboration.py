import unittest
from recover_trading.gold_v2_engine import Bar
from recover_trading.gold_v2_mark_model import corroborate_five_minute,evaluate_mark
NOW=3600000
def frame(sec):
    return [Bar(t,100,101,99,100,0) for t in range(NOW-249*sec,NOW+1,sec)]
def sample():
    b=frame(300);t=b[140].ts;b[140]=Bar(t,100,130,99,100,0)
    f=[Bar(x,100,101,99,100,0) for x in range(t-240,t+1,60)]
    f[2]=Bar(t-120,100,130,99,100,0)
    return b,t,f
class FiveMinuteTests(unittest.TestCase):
    def test_valid(self):
        b,t,f=sample()
        self.assertEqual(corroborate_five_minute(b,b,{t:(f,f)},NOW)["status"],"historical_volatility_corroborated")
    def test_missing(self):
        b,t,f=sample()
        self.assertEqual(corroborate_five_minute(b,b,{},NOW)["status"],"historical_extreme_range_unverified")
    def test_gap(self):
        b,t,f=sample()
        self.assertEqual(corroborate_five_minute(b,b,{t:(f[:-1],f)},NOW)["status"],"historical_extreme_range_unverified")
    def test_invalid(self):
        b,t,f=sample();bad=list(f);bad[1]=Bar(f[1].ts,100,98,99,100,0)
        self.assertEqual(corroborate_five_minute(b,b,{t:(bad,f)},NOW)["status"],"historical_extreme_range_unverified")
    def test_mismatch(self):
        b,t,f=sample();bad=list(f);bad[2]=Bar(f[2].ts,100,129,99,100,0)
        self.assertEqual(corroborate_five_minute(b,b,{t:(f,bad)},NOW)["status"],"historical_extreme_range_unverified")
    def test_peer(self):
        b,t,f=sample()
        self.assertEqual(corroborate_five_minute(b,frame(300),{t:(f,f)},NOW)["status"],"historical_extreme_range_unverified")
    def test_current_shock(self):
        b,t,f=sample();b[-1]=Bar(NOW,100,130,99,100,0)
        self.assertEqual(corroborate_five_minute(b,b,{t:(f,f)},NOW)["status"],"current_true_range_unverified")
    def test_stale(self):
        b,t,f=sample()
        self.assertEqual(corroborate_five_minute(b,b,{t:(f,f)},NOW+300)["status"],"stale")
    def test_evaluation(self):
        b,t,f=sample()
        x=evaluate_mark({300:b,900:frame(900),3600:frame(3600)},{300:b},[],NOW,five_minute_evidence={t:(f,f)})
        self.assertEqual(x["status"],"observed")
        self.assertFalse(x["execution_eligible"])

def multiple():
    primary=frame(300)
    peer=[Bar(b.ts,100,101.5,98.5,100,0) for b in primary]
    times=[]
    for i in range(50,207,12):
        t=primary[i].ts
        # 21 > 8*2 on primary, but 21 < 8*3 on the peer.
        primary[i]=peer[i]=Bar(t,100,120,99,100,0)
        times.append(t)
    return primary,peer,times

def minute_proof(b):
    return [Bar(t,b.o,b.h,b.l,b.c,0) for t in range(b.ts-240,b.ts+1,60)]

def proofs(primary,peer,times):
    a={b.ts:b for b in primary};b={v.ts:v for v in peer}
    return {t:(minute_proof(a[t]),minute_proof(b[t])) for t in times}

class MultiAnomalyTests(unittest.TestCase):
    def test_fourteen_reconstructed_different_labels(self):
        from recover_trading.gold_v2_feed_diagnostics import anomalies
        primary,peer,times=multiple()
        self.assertEqual(len(times),14)
        self.assertEqual(len(anomalies(primary)),14)
        self.assertEqual(anomalies(peer),[])
        x=corroborate_five_minute(primary,peer,proofs(primary,peer,times),NOW)
        self.assertEqual(x["status"],"historical_volatility_corroborated")
        self.assertEqual(x["corroborated"],times)
        self.assertTrue(all(not e["peer_anomaly"] for e in x["evidence"]))

    def test_incomplete_batch_remains_unverified(self):
        primary,peer,times=multiple()
        x=corroborate_five_minute(primary,peer,proofs(primary,peer,times[:4]),NOW)
        self.assertEqual(x["status"],"historical_extreme_range_unverified")
        self.assertEqual(x["corroborated"],times[:4])
        self.assertEqual(x["unverified"],times[4:])

    def test_range_ratio_not_relaxed(self):
        primary,peer,times=multiple()
        i=next(i for i,b in enumerate(peer) if b.ts==times[-1])
        peer[i]=Bar(times[-1],100,115,99,100,0)
        x=corroborate_five_minute(primary,peer,proofs(primary,peer,times),NOW)
        self.assertEqual(x["status"],"historical_extreme_range_unverified")
        self.assertEqual(x["unverified"],times[-1:])

    def test_structural_fault_still_rejected(self):
        primary,peer,times=multiple()
        evidence=proofs(primary,peer,times)
        primary[1]=Bar(primary[1].ts,100,98,99,100,0)
        self.assertEqual(corroborate_five_minute(primary,peer,evidence,NOW)["status"],"invalid_ohlcv")

    def test_bounded_cache_and_native_revision(self):
        from unittest.mock import patch
        from recover_trading.gold_v2_mark_hybrid import FiveMinuteEvidence
        primary,peer,times=multiple()
        a,b=object(),object()
        readers=(object(),object())
        now=[10]
        cache=FiveMinuteEvidence(clock=lambda:now[0])
        calls=[]
        def collect(reader,name,sec,t,count):
            calls.append((reader,t))
            self.assertEqual((name,sec,count),("1m",60,5))
            source=primary if reader is readers[0] else peer
            return minute_proof(next(v for v in source if v.ts==t))
        with patch("recover_trading.gold_v2_mark_hybrid.collect_exact",side_effect=collect):
            for i,expected in enumerate((4,8,12,14)):
                prev=len(calls)
                observed=cache.collect(primary,peer,NOW,a,b,*readers)
                self.assertEqual(len(observed),expected)
                self.assertLessEqual(len(calls)-prev,8)
                now[0]+=15
            prev=len(calls)
            self.assertEqual(len(cache.collect(primary,peer,NOW,a,b,*readers)),14)
            self.assertEqual(len(calls),prev)
            i=next(i for i,v in enumerate(primary) if v.ts==times[0])
            primary[i]=Bar(times[0],100,121,99,100,0)
            cache.collect(primary,peer,NOW,a,b,*readers)
            self.assertEqual(len(calls)-prev,2)
            now[0]+=301
            self.assertEqual(len(cache.collect(primary,peer,NOW,a,b,*readers)),4)
            self.assertEqual(len(cache.collect(primary,peer,NOW,object(),b,*readers)),4)

    def test_missing_request_does_not_starve_other_flags(self):
        from unittest.mock import patch
        from recover_trading.gold_v2_mark_hybrid import FiveMinuteEvidence
        primary,peer,times=multiple()
        a,b=object(),object();readers=(object(),object())
        cache=FiveMinuteEvidence(clock=lambda:1)
        def collect(reader,name,sec,t,count):
            if t==times[0]:raise ValueError("missing")
            return minute_proof(next(v for v in primary if v.ts==t))
        with patch("recover_trading.gold_v2_mark_hybrid.collect_exact",side_effect=collect):
            for _ in range(5):
                observed=cache.collect(primary,peer,NOW,a,b,*readers)
            self.assertEqual(set(observed),set(times[1:]))
            self.assertEqual(corroborate_five_minute(primary,peer,observed,NOW)["unverified"],times[:1])

class CombinedRangeAgreementTests(unittest.TestCase):
    def observation(self,r1,r2,*,close1=10000,close2=10000):
        primary=[Bar(t,10000,10000.05,9999.95,10000,0)
                 for t in range(NOW-249*300,NOW+1,300)]
        peer=list(primary)
        t=primary[140].ts
        primary[140]=Bar(t,10000,10000+r1,10000,close1,0)
        peer[140]=Bar(t,10000,10000+r2,10000,close2,0)
        return primary,peer,t,proofs(primary,peer,[t])

    def test_minor_difference_both_directions(self):
        for a,b in ((2.6,2),(2,2.6)):
            with self.subTest(a=a,b=b):
                primary,peer,t,evidence=self.observation(a,b)
                x=corroborate_five_minute(primary,peer,evidence,NOW)
                self.assertEqual(x["corroborated"],[t])
                self.assertEqual(x["evidence"][0]["range_agreement"],"bounded_absolute")

    def test_large_absolute_difference_rejected(self):
        primary,peer,t,evidence=self.observation(5.2,4)
        x=corroborate_five_minute(primary,peer,evidence,NOW)
        self.assertEqual(x["unverified"],[t])
        self.assertIsNone(x["evidence"][0]["range_agreement"])

    def test_large_relative_difference_rejected(self):
        for a,b in ((1.7,1),(1,1.7)):
            with self.subTest(a=a,b=b):
                primary,peer,t,evidence=self.observation(a,b)
                x=corroborate_five_minute(primary,peer,evidence,NOW)
                self.assertEqual(x["unverified"],[t])

    def test_missing_proof_still_rejected(self):
        primary,peer,t,evidence=self.observation(2.6,2)
        x=corroborate_five_minute(primary,peer,{},NOW)
        self.assertEqual(x["unverified"],[t])

    def test_bad_reconstruction_still_rejected(self):
        primary,peer,t,evidence=self.observation(2.6,2)
        a,b=evidence[t]
        a=[Bar(v.ts,v.o,v.h-.1,v.l,v.c,v.volume) for v in a]
        x=corroborate_five_minute(primary,peer,{t:(a,b)},NOW)
        self.assertEqual(x["unverified"],[t])

    def test_original_relative_path_preserved(self):
        primary,peer,t,evidence=self.observation(20,19)
        x=corroborate_five_minute(primary,peer,evidence,NOW)
        self.assertEqual(x["corroborated"],[t])
        self.assertEqual(x["evidence"][0]["range_agreement"],"relative")

    def test_latest_shock_still_rejected(self):
        primary,peer,t,evidence=self.observation(2.6,2)
        primary[-1]=Bar(NOW,10000,10002,10000,10000,0)
        self.assertEqual(corroborate_five_minute(primary,peer,evidence,NOW)["status"],
                         "current_true_range_unverified")
