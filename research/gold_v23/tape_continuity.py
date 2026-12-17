"""Independent, public XAUTUSD demo collector. No broker credentials or order code."""
import asyncio
import json
import os
import signal
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from .live_tape import Tape, observe, MAX_ROWS
from .broker_observation import dec, integer
from .public_feeds import fetch

ROOT=Path("/var/lib/recover-gold-public-tape")
PATH=ROOT/"v23-tape-continuity.sqlite"
REST_PATH=ROOT/"v23-tape-recent.sqlite"
RECENT="https://cdn-ind.testnet.deltaex.org/v2/trades/XAUTUSD"
US=1000000
BAR=300*US


class Reader(Tape):
    """Short read-only snapshot. Never initialize or repair the collector's file."""
    def __init__(self,scope,path=PATH):
        self.scope=scope
        self.path=Path(path)
        st=self.path.lstat()
        if (self.path.resolve()!=self.path or not self.path.is_file() or st.st_nlink!=1
                or st.st_uid!=os.geteuid() or st.st_mode&0o077):
            raise ValueError("untrusted_tape")
    def connect(self,readonly=True):
        if not readonly:raise PermissionError("read_only")
        return sqlite3.connect(self.path.as_uri()+"?mode=ro",uri=True,timeout=0.05)
    def recent(self,now):
        with closing(self.connect()) as db:
            self.check(db)
            last=db.execute("SELECT max(through_us) FROM sessions WHERE ended=0").fetchone()[0]
            return last is not None and 0<=now*US-last<=30*US

def external_ready(scope):
    try:return Reader(scope).recent(time.time())
    except (OSError,sqlite3.Error,ValueError):return False

def supplement(bars,scope,units):
    missing=[b for b in bars if b.prints is None]
    if not missing:return bars
    by_time={}
    for path in (PATH,REST_PATH):
        try:recovered=Reader(scope,path).attach(missing,contract_units=units)
        except FileNotFoundError:continue
        by_time.update({b.start:b for b in recovered if b.prints is not None})
        missing=[b for b in missing if b.start not in by_time]
        if not missing:break
    return tuple(by_time.get(b.start,b) for b in bars)

def estimate(bars):
    """Display only. Typical-price candle VWAP cannot satisfy a native print check."""
    if not bars:return None
    anchor=(bars[-1].end-1)//86400*86400
    window=[b for b in bars if b.start>=anchor]
    if any(b.start!=anchor+i*300 for i,b in enumerate(window)):return None
    size=sum(b.volume for b in window)
    if size<=0:return None
    return sum(b.volume*(b.high+b.low+b.close)/3 for b in window)/size


class Recent:
    """Union fully enclosed timestamp buckets, never individual anonymous trades.

    Page edges can split simultaneous trades. Ignore both edge timestamps and
    keep all identical prints in each interior bucket. Never bridge disjoint
    pages. The existing Tape.attach checks volume and OHLC before use.
    """
    def __init__(self,tape):
        self.tape=tape
        self.lo=self.hi=0
        self.buckets={}

    def ingest(self,doc,now_us):
        rows=doc["result"]
        if doc.get("success") is not True or not isinstance(rows,list) or not 2<=len(rows)<=1000:
            raise ValueError("incomplete_recent_trades")
        page={}
        prev=now_us
        for row in rows:
            stamp=integer(row["timestamp"])
            price,quantity=dec(row["price"]),dec(row["size"])
            if (row["symbol"]!="XAUTUSD" or not now_us-4*86400*US<=stamp<=prev
                    or min(price,quantity)<=0):raise ValueError("invalid_recent_trade")
            page.setdefault(stamp,[]).append((price,quantity))
            prev=stamp
        lo,hi=min(page)+1,max(page)
        if lo>=hi:return 0
        page={k:list(reversed(v)) for k,v in page.items() if lo<=k<hi}
        if hi<self.lo:return 0
        if lo>self.hi or not self.hi:
            self.lo,self.hi,self.buckets=lo,hi,page
        else:
            left,right=max(lo,self.lo),min(hi,self.hi)
            if ({k:v for k,v in page.items() if left<=k<right} !=
                    {k:v for k,v in self.buckets.items() if left<=k<right}):
                self.lo=self.hi=0
                self.buckets={}
                raise ValueError("conflicting_trade_page")
            self.lo=min(lo,self.lo)
            self.hi=max(hi,self.hi)
            self.buckets.update(page)
        if len(self.buckets)>50000:
            self.__init__(self.tape)
            raise ValueError("replay_budget")
        count=0
        start=((self.lo+BAR-1)//BAR)*BAR
        while start+BAR<=self.hi and start+BAR<=now_us:
            prints=[(t,str(p),str(q)) for t in sorted(self.buckets) if start<=t<start+BAR
                    for p,q in self.buckets[t]]
            count+=self._store(start,prints,now_us)
            start+=BAR
        self.lo=max(self.lo,min(start,self.hi))
        self.buckets={k:v for k,v in self.buckets.items() if k>=self.lo}
        return count

    def _store(self,start,prints,now):
        with closing(self.tape.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            self.tape.check(db)
            if self.tape._last_prune_us is None or now-self.tape._last_prune_us>=3600*US:
                self.tape._retain(db,now)
            if db.execute("SELECT 1 FROM sessions WHERE start_us=? AND through_us=? AND ended=1",
                          (start,start+BAR)).fetchone():return 0
            if db.execute("SELECT count(*) FROM prints").fetchone()[0]+len(prints)>MAX_ROWS:
                raise ValueError("tape_full")
            sid=db.execute("INSERT INTO sessions(start_us,through_us,ended) VALUES(?,?,1)",
                           (start,start+BAR)).lastrowid
            db.executemany("INSERT INTO prints VALUES(?,?,?,?,?)",[(sid,t,now,p,q) for t,p,q in prints])
            return 1

def recover(tape,stop):
    recent=Recent(tape)
    delay=30
    while not stop.is_set():
        try:
            data=fetch(RECENT)
            count=recent.ingest(json.loads(data),time.time_ns()//1000)
            if count:print("recent_trade_windows_staged",count,flush=True)
            delay=30
        except Exception as exc:
            delay=min(900,delay*2)
            print("recent_trade_retry",type(exc).__name__,delay,flush=True)
        stop.wait(delay)


def main():
    import argparse,fcntl
    from .operational_entry import CONFIG_PATH,config_value,protected_file,verify_runtime,parse
    p=argparse.ArgumentParser()
    p.add_argument("--commit",required=True)
    p.add_argument("--manifest",required=True)
    args=p.parse_args()
    raw=protected_file(CONFIG_PATH,65536)
    verify_runtime(Path(__file__).resolve().parents[2],raw,commit=args.commit,manifest_sha256=args.manifest)
    scope,_=config_value(parse(raw,65536))
    if ROOT.resolve()!=ROOT or ROOT.stat().st_uid!=os.geteuid() or ROOT.stat().st_mode&0o077:
        raise PermissionError("private_collector_directory_required")
    with (ROOT/"collector.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        stop=threading.Event()
        for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:stop.set())
        tape=Tape(PATH,scope)
        t=threading.Thread(target=recover,args=(Tape(REST_PATH,scope),stop),daemon=True)
        t.start()
        try:asyncio.run(observe(tape,stop))
        finally:stop.set();t.join(timeout=10)

if __name__=="__main__":main()
