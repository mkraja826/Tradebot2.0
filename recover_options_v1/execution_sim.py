"""Offline, deterministic multi-leg fill simulator and journal.

No broker adapter, account credentials, order construction or submission.
The simulator models one already defined-risk BTC/ETH option bundle per
journal. Synthetic receipts are NOT exchange fills or margin evidence.
"""
import argparse
import contextlib
import dataclasses
import hashlib
import json
import math
import sqlite3
import tempfile
import unittest
from pathlib import Path

from strategies import Leg, metrics

@dataclasses.dataclass(frozen=True)
class Plan:
    asset:str
    expiry:str
    legs:tuple
    def validate(self):
        if self.asset not in ("BTC","ETH") or not isinstance(self.expiry,str) or len(self.expiry)!=6 or not self.expiry.isdigit():
            raise ValueError("invalid plan identity")
        if not 1<=len(self.legs)<=4 or any(abs(l.qty)>100 for l in self.legs):
            raise ValueError("unsupported bundle size")
        if len({(l.kind,l.strike) for l in self.legs})!=len(self.legs):
            raise ValueError("duplicate leg")
        m=metrics(self.legs)
        if m["unlimited_loss"] or m["max_loss"] is None:raise ValueError("undefined risk")
        # Restrict to long wings covering every short of the same option type.
        # This is stricter than bounded terminal payoff alone.
        for kind in ("C","P"):
            longs=sum(l.qty for l in self.legs if l.kind==kind and l.qty>0)
            shorts=sum(-l.qty for l in self.legs if l.kind==kind and l.qty<0)
            if shorts>longs:raise ValueError("uncovered short leg")

def canonical(obj):return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)

class Simulator:
    def __init__(self,plan):
        plan.validate()
        self.plan=plan
        self.opened=[0]*len(plan.legs)
        self.closed=[0]*len(plan.legs)
        self.closing=False
        self.events={}
        self.cash=0.
        self.fees=0.
    @property
    def remaining(self):return [o-c for o,c in zip(self.opened,self.closed)]
    def phase(self):
        ls=self.plan.legs
        if self.closing:
            if any(q and l.qty<0 for q,l in zip(self.remaining,ls)):return "closing_shorts"
            if any(self.remaining):return "closing_longs"
            return "closed"
        if any(o<l.qty for o,l in zip(self.opened,ls) if l.qty>0):return "opening_longs"
        if any(o<abs(l.qty) for o,l in zip(self.opened,ls) if l.qty<0):return "opening_shorts"
        return "active"
    def apply(self,event):
        if not isinstance(event,dict) or not isinstance(event.get("id"),str) or not 1<=len(event["id"])<=128:
            raise ValueError("invalid event id")
        encoded=canonical(event);key=event["id"]
        if key in self.events:
            if self.events[key]!=encoded:raise ValueError("conflicting duplicate receipt")
            return False
        if len(self.events)>=10000:raise ValueError("journal limit")
        kind=event.get("kind")
        if kind in ("abort","request_close"):
            if set(event)!={"id","kind"} or self.closing:raise ValueError("invalid close request")
            self.closing=True
        elif kind in ("open_fill","close_fill"):
            if set(event)!={"id","kind","leg","qty","price","fee"}:raise ValueError("invalid fill fields")
            i,q,price,fee=(event[k] for k in ("leg","qty","price","fee"))
            if type(i) is not int or not 0<=i<len(self.plan.legs) or type(q) is not int or q<=0:
                raise ValueError("invalid fill quantity")
            if not all(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) and x>=0 for x in (price,fee)):
                raise ValueError("invalid fill economics")
            l=self.plan.legs[i];phase=self.phase()
            if kind=="open_fill":
                expected="opening_longs" if l.qty>0 else "opening_shorts"
                if phase!=expected or self.opened[i]+q>abs(l.qty):raise ValueError("unexpected or excess opening fill")
                self.opened[i]+=q;direction=1 if l.qty>0 else -1
            else:
                expected="closing_longs" if l.qty>0 else "closing_shorts"
                if phase!=expected or q>self.remaining[i]:raise ValueError("unexpected or excess closing fill")
                self.closed[i]+=q;direction=-1 if l.qty>0 else 1
            self.cash-=direction*q*l.multiplier*price+fee
            self.fees+=fee
        else:raise ValueError("unknown event type")
        self.events[key]=encoded
        return True
    def snapshot(self):
        return dict(phase=self.phase(),opened=self.opened[:],closed=self.closed[:],
            remaining=self.remaining,net_cash=self.cash,fees=self.fees,
            realized_pnl=self.cash if self.phase()=="closed" else None,
            receipt_count=len(self.events),execution_enabled=False,synthetic=True)
    def reconcile(self,observed):
        # No adoption or automatic repair of discrepancies.
        expected=[q if l.qty>0 else -q for q,l in zip(self.remaining,self.plan.legs)]
        if not isinstance(observed,list) or len(observed)!=len(expected) or any(type(x) is not int for x in observed):
            raise ValueError("invalid synthetic reconciliation input")
        return dict(matches=observed==expected,expected=expected,observed=observed,
            review_required=observed!=expected,execution_enabled=False,synthetic=True)

@contextlib.contextmanager
def connection(path,timeout=5):
    db=sqlite3.connect(path,timeout=timeout)
    try:
        db.execute("PRAGMA synchronous=FULL")
        with db:yield db
    finally:db.close()


class Journal:
    """Atomic append/replay; no side effects outside the dedicated test DB."""
    def __init__(self,path,plan):
        self.path=path;self.plan=plan;plan.validate()
        self.digest=hashlib.sha256(canonical(dataclasses.asdict(plan)).encode()).hexdigest()
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS plan_identity (id INTEGER PRIMARY KEY CHECK(id=1), digest TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS sim_receipts (seq INTEGER PRIMARY KEY,event_id TEXT UNIQUE NOT NULL,payload TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO plan_identity VALUES(1,?)",(self.digest,))
            exists=db.execute("SELECT count(*) FROM sqlite_master WHERE name='sim_head'").fetchone()[0]
            if not exists and db.execute("SELECT count(*) FROM sim_receipts").fetchone()[0]:
                raise ValueError("legacy simulation journal requires independent review")
            db.execute("CREATE TABLE IF NOT EXISTS sim_hashes(seq INTEGER PRIMARY KEY,event_id TEXT NOT NULL,payload_hash TEXT NOT NULL,chain_hash TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS sim_head(id INTEGER PRIMARY KEY CHECK(id=1),seq INTEGER NOT NULL,hash TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO sim_head VALUES(1,0,?)",(self.digest,))
            self._replay(db)
    def _insert(self,db,event):
        seq,previous=db.execute("SELECT seq,hash FROM sim_head WHERE id=1").fetchone()
        payload=canonical(event);ph=hashlib.sha256(payload.encode()).hexdigest()
        head=hashlib.sha256(canonical([self.digest,seq+1,previous,event["id"],ph]).encode()).hexdigest()
        db.execute("INSERT INTO sim_receipts(seq,event_id,payload) VALUES(?,?,?)",(seq+1,event["id"],payload))
        db.execute("INSERT INTO sim_hashes VALUES(?,?,?,?)",(seq+1,event["id"],ph,head))
        db.execute("UPDATE sim_head SET seq=?,hash=? WHERE id=1",(seq+1,head))
    def _replay(self,db):
        if db.execute("SELECT digest FROM plan_identity WHERE id=1").fetchone()!=(self.digest,):
            raise ValueError("journal belongs to another bundle")
        sim=Simulator(self.plan)
        previous=self.digest;n=0
        for seq,eid,payload,he,ph,head in db.execute("SELECT r.seq,r.event_id,r.payload,h.event_id,h.payload_hash,h.chain_hash FROM sim_receipts r LEFT JOIN sim_hashes h ON h.seq=r.seq ORDER BY r.seq"):
            n+=1
            if seq!=n or he!=eid or hashlib.sha256(payload.encode()).hexdigest()!=ph or head!=hashlib.sha256(canonical([self.digest,seq,previous,eid,ph]).encode()).hexdigest():
                raise ValueError("simulation journal chain mismatch")
            previous=head
            event=json.loads(payload)
            if event.get("id")!=eid:raise ValueError("receipt integrity failure")
            sim.apply(event)
        if db.execute("SELECT seq,hash FROM sim_head WHERE id=1").fetchone()!=(n,previous) or db.execute("SELECT count(*) FROM sim_hashes").fetchone()[0]!=n:
            raise ValueError("simulation journal head mismatch")
        return sim
    def append(self,event):
        with connection(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            sim=self._replay(db)
            if sim.apply(event):
                self._insert(db,event)
            return sim.snapshot()
    def recover(self):
        with connection(self.path) as db:
            db.execute("BEGIN")
            return self._replay(db).snapshot()

def fill(id,kind,leg,qty,price=2.,fee=.01):
    return dict(id=id,kind=kind,leg=leg,qty=qty,price=price,fee=fee)

class Tests(unittest.TestCase):
    def plan(self):
        return Plan("BTC","081226",(Leg("C",100,2,5),Leg("C",110,-2,2)))
    def start(self):return Simulator(self.plan())
    def active(self):
        s=self.start();s.apply(fill("a","open_fill",0,2));s.apply(fill("b","open_fill",1,2));return s
    def test_short_first(self):
        with self.assertRaises(ValueError):self.start().apply(fill("a","open_fill",1,1))
    def test_partial_hedge(self):
        s=self.start();s.apply(fill("a","open_fill",0,1))
        self.assertEqual(s.phase(),"opening_longs")
        with self.assertRaises(ValueError):s.apply(fill("b","open_fill",1,1))
    def test_active(self):self.assertEqual(self.active().phase(),"active")
    def test_partial_short(self):
        s=self.start();s.apply(fill("a","open_fill",0,2));s.apply(fill("b","open_fill",1,1))
        self.assertEqual(s.phase(),"opening_shorts")
    def test_abort_partial(self):
        s=self.start();s.apply(fill("a","open_fill",0,1));s.apply(dict(id="b",kind="abort"))
        self.assertEqual(s.phase(),"closing_longs")
        s.apply(fill("c","close_fill",0,1));self.assertEqual(s.phase(),"closed")
    def test_abort_partial_short(self):
        s=self.start();s.apply(fill("a","open_fill",0,2));s.apply(fill("b","open_fill",1,1))
        s.apply(dict(id="c",kind="abort"));self.assertEqual(s.phase(),"closing_shorts")
        s.apply(fill("d","close_fill",1,1));self.assertEqual(s.phase(),"closing_longs")
    def test_protect_close(self):
        s=self.active();s.apply(dict(id="c",kind="request_close"))
        with self.assertRaises(ValueError):s.apply(fill("d","close_fill",0,1))
        s.apply(fill("e","close_fill",1,1));self.assertEqual(s.phase(),"closing_shorts")
    def test_complete(self):
        s=self.active();s.apply(dict(id="c",kind="request_close"))
        s.apply(fill("d","close_fill",1,2));s.apply(fill("e","close_fill",0,2))
        self.assertEqual(s.phase(),"closed");self.assertAlmostEqual(s.snapshot()["realized_pnl"],-.04)
    def test_duplicate(self):
        s=self.start();e=fill("a","open_fill",0,1);self.assertTrue(s.apply(e));self.assertFalse(s.apply(e))
        self.assertEqual(s.opened,[1,0])
    def test_conflict(self):
        s=self.start();s.apply(fill("a","open_fill",0,1))
        with self.assertRaises(ValueError):s.apply(fill("a","open_fill",0,2))
    def test_overfill(self):
        with self.assertRaises(ValueError):self.start().apply(fill("a","open_fill",0,3))
    def test_uncovered(self):
        with self.assertRaises(ValueError):Simulator(Plan("BTC","081226",(Leg("P",100,-1,2),)))
    def test_reconcile(self):
        s=self.active();self.assertTrue(s.reconcile([2,-2])["matches"]);self.assertTrue(s.reconcile([2,-1])["review_required"])
    def test_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"sim.sqlite";j=Journal(path,self.plan());e=fill("a","open_fill",0,1)
            a=j.append(e);j2=Journal(path,self.plan());self.assertEqual(j2.recover(),a);self.assertEqual(j2.append(e),a)
            self.assertEqual(j2.append(fill("b","open_fill",0,1))["phase"],"opening_shorts")
    def test_rollback(self):
        with tempfile.TemporaryDirectory() as d:
            j=Journal(Path(d)/"sim.sqlite",self.plan())
            with self.assertRaises(ValueError):j.append(fill("a","open_fill",1,1))
            self.assertEqual(j.recover()["receipt_count"],0)
    def test_plan_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"sim.sqlite";Journal(path,self.plan())
            with self.assertRaises(ValueError):Journal(path,Plan("ETH","081226",self.plan().legs))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    p.error("offline synthetic simulator only")
