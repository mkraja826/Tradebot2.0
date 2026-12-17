"""Persistent public demo trade observations; no private client or orders.

The venue stream has no documented trade sequence or unique ID. Connection
coverage alone never certifies completeness: closed candle contract volume and
OHLC must also match. Reconnects, duplicate delivery and dropped trades cannot
silently become complete tape. Each resulting print is an actual observation.
"""
import asyncio,json,os,sqlite3,time
from contextlib import closing
from pathlib import Path
from dataclasses import replace
from decimal import Decimal
from .execution_contract import Scope,canonical
from .broker_observation import integer,number,dec
from .historical_backtest import valid_bar
from .vwap_mean_reversion import TradePrint

URL="wss://socket-ind-pub.testnet.deltaex.org"
APP_ID=0x47532354
MAX_ROWS=1000000

class Tape:
    def __init__(self,path,scope):
        self.path=Path(path).absolute();self.scope=scope
        self._last_prune_us=None
        if (not isinstance(scope,Scope) or not scope.valid() or not self.path.name.startswith("v23-tape-")
            or self.path.suffix!=".sqlite" or any(x.is_symlink() for x in (self.path,*self.path.parents))):
            raise ValueError("dedicated_demo_tape_required")
        created=False
        try:fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd);created=True
        except FileExistsError:pass
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            if created:
                db.execute(f"PRAGMA application_id={APP_ID}")
                db.execute("CREATE TABLE scope(value TEXT NOT NULL)")
                db.execute("INSERT INTO scope VALUES(?)",(canonical(scope.__dict__),))
                db.execute("CREATE TABLE sessions(id INTEGER PRIMARY KEY,start_us INTEGER NOT NULL,through_us INTEGER NOT NULL,ended INTEGER NOT NULL DEFAULT 0)")
                db.execute("CREATE TABLE prints(session_id INTEGER NOT NULL,trade_us INTEGER NOT NULL,publish_us INTEGER NOT NULL,price TEXT NOT NULL,contracts TEXT NOT NULL)")
                db.execute("CREATE INDEX print_time ON prints(trade_us)")
            self.check(db)
    def connect(self,readonly=False):
        db=sqlite3.connect(self.path.as_uri()+("?mode=ro" if readonly else "?mode=rw"),uri=True,timeout=3)
        if readonly:db.execute("PRAGMA query_only=ON")
        else:db.execute("PRAGMA synchronous=FULL")
        return db
    def check(self,db):
        if db.execute("PRAGMA application_id").fetchone()[0]!=APP_ID or db.execute("SELECT value FROM scope").fetchall()!=[(canonical(self.scope.__dict__),)]:
            raise ValueError("foreign_tape")
    def _retain(self,db,at_us):
        cutoff=at_us-4*86400*1000000
        db.execute("DELETE FROM prints WHERE trade_us<?",(cutoff,))
        db.execute("DELETE FROM sessions WHERE through_us<?",(cutoff,))
        # Never certify an empty interval in a session whose prints were pruned.
        db.execute("UPDATE sessions SET start_us=? WHERE start_us<?",(cutoff,cutoff))
        self._last_prune_us=at_us

    def start(self,at_us):
        if type(at_us) is not int or at_us<=0:raise ValueError("invalid_stream_time")
        with closing(self.connect()) as db,db:
            self.check(db)
            # Retain four days, enough for the native 720-bar feature history.
            self._retain(db,at_us)
            db.execute("INSERT INTO sessions(start_us,through_us) VALUES(?,?)",(at_us,at_us))
            return db.execute("SELECT last_insert_rowid()").fetchone()[0]
    def progress(self,sid,at_us,*,ended=False):
        if type(at_us) is not int or type(ended) is not bool:raise ValueError("invalid_stream_time")
        with closing(self.connect()) as db,db:
            self.check(db)
            row=db.execute("SELECT start_us,through_us,ended FROM sessions WHERE id=?",(sid,)).fetchone()
            if not row or row[2] or at_us<row[1]:raise ValueError("stream_session_changed")
            db.execute("UPDATE sessions SET through_us=?,ended=? WHERE id=?",(at_us,int(ended),sid))
    def end(self,sid):
        """End coverage at the last confirmed observation, not disconnect time."""
        with closing(self.connect()) as db,db:
            self.check(db)
            db.execute("UPDATE sessions SET ended=1 WHERE id=? AND ended=0",(sid,))
    def record(self,sid,message,received_us):
        if (not isinstance(message,dict) or message.get("type")!="trades" or message.get("sy")!=self.scope.symbol
            or type(received_us) is not int):raise ValueError("foreign_trade_message")
        t,pub=message["t"],message["ts"]
        price,size=dec(message["p"]),dec(message["s"])
        if (type(t) is not int or type(pub) is not int or not 0<t<=pub<=received_us+2000000
            or received_us-pub>30000000 or min(price,size)<=0):raise ValueError("invalid_trade_message")
        with closing(self.connect()) as db,db:
            self.check(db)
            row=db.execute("SELECT start_us,through_us,ended FROM sessions WHERE id=?",(sid,)).fetchone()
            if not row or row[2] or received_us<row[1] or t<row[0]:raise ValueError("trade_outside_session")
            if self._last_prune_us is None or received_us-self._last_prune_us>=3600*1000000:
                # An active stream may never reconnect. Advance its last observation
                # before pruning so the current session cannot delete itself.
                db.execute("UPDATE sessions SET through_us=? WHERE id=?",(received_us,sid))
                self._retain(db,received_us)
            if db.execute("SELECT count(*) FROM prints").fetchone()[0]>=MAX_ROWS:raise ValueError("bounded_tape_capacity")
            # No invented identity or deduplication: same-time same-size trades
            # may be genuine. Duplicate delivery fails later candle reconciliation.
            db.execute("INSERT INTO prints VALUES(?,?,?,?,?)",(sid,t,pub,str(price),str(size)))
            db.execute("UPDATE sessions SET through_us=? WHERE id=?",(received_us,sid))
    def attach(self,bars,*,contract_units):
        units=dec(contract_units)
        if units<=0:raise ValueError("invalid_contract_units")
        result=[]
        with closing(self.connect(True)) as db:
            db.execute("BEGIN");self.check(db)
            # One snapshot for the full frame. Bound memory even on reconnect storms.
            spans=db.execute("SELECT id,start_us,through_us FROM sessions ORDER BY id DESC LIMIT 257").fetchall()
            for b in bars:
                if not valid_bar(b):raise ValueError("invalid_completed_bar")
                start,end=b.start*1000000,b.end*1000000
                # One uninterrupted subscription must cover the entire interval.
                if len(spans)<=256:
                    sessions=[(sid,) for sid,lo,hi in spans if lo<=start and end<=hi]
                else:
                    sessions=db.execute("SELECT id FROM sessions WHERE start_us<=? AND through_us>=? ORDER BY id DESC LIMIT 17",(start,end)).fetchall()
                certified=None;conflict=False;prints=None
                # A reconnect or overlapping observer never erases an older
                # independently certified interval. Never join partial sessions.
                if len(sessions)<=16:
                    for (sid,) in sessions:
                        rows=db.execute("SELECT trade_us,price,contracts FROM prints WHERE session_id=? AND trade_us>=? AND trade_us<? ORDER BY trade_us,rowid",(sid,start,end)).fetchall()
                        normalized=tuple((t,Decimal(px),Decimal(q)) for t,px,q in rows)
                        volume=sum((q for _,_,q in normalized),Decimal(0))
                        complete=volume==dec(b.volume)
                        if normalized:
                            prices=[px for _,px,_ in normalized]
                            complete=complete and (prices[0],max(prices),min(prices),prices[-1])==tuple(dec(v) for v in (b.open,b.high,b.low,b.close))
                        else:complete=complete and b.open==b.high==b.low==b.close
                        if not complete:continue
                        if certified is None:certified=normalized
                        elif certified!=normalized:conflict=True;break
                    if certified is not None and not conflict:
                        prints=tuple(TradePrint(t//1000000,number(px),number(q*units)) for t,px,q in certified)
                result.append(replace(b,prints=prints))
        return tuple(result)

async def observe(tape,stop,*,connect=None,clock=time.time_ns):
    """Observe only; caller owns lifecycle, never a service installer.

    Stop is an ordinary threading.Event. Cancellation marks the session ended.
    Reconnection begins a new coverage interval, never bridges missing history.
    """
    if not isinstance(tape,Tape):raise ValueError("demo_tape_required")
    if connect is None:
        from websockets.asyncio.client import connect
    while not stop.is_set():
        sid=None
        try:
            async with connect(URL,open_timeout=10,close_timeout=3,ping_interval=10,ping_timeout=10,max_size=65536,proxy=None) as ws:
                await ws.send(json.dumps({"type":"subscribe","payload":{"channels":[{"name":"trades","symbols":[tape.scope.symbol]}]}}))
                ack=json.loads(await asyncio.wait_for(ws.recv(),timeout=15))
                if (ack.get("type")!="subscriptions" or {"name":"trades","symbols":[tape.scope.symbol]} not in ack.get("channels",[])):
                    raise ValueError("trade_subscription_not_confirmed")
                sid=tape.start(clock()//1000)
                while not stop.is_set():
                    try:raw=await asyncio.wait_for(ws.recv(),timeout=5)
                    except asyncio.TimeoutError:
                        pong=await ws.ping();await asyncio.wait_for(pong,timeout=5)
                        tape.progress(sid,clock()//1000);continue
                    data=json.loads(raw)
                    if data.get("type")=="trades":tape.record(sid,data,clock()//1000)
        except asyncio.CancelledError:raise
        except Exception:pass  # A source failure cannot change engine enablement.
        finally:
            if sid is not None:
                try:tape.end(sid)
                except (ValueError,OSError,sqlite3.Error):pass
        if not stop.is_set():await asyncio.sleep(5)
