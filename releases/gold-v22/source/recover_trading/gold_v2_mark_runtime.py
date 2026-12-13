"""Dedicated demo mark execution loop; independent of the research worker.

No live installation or automatic enablement. The local owner lock is
cooperative; operator must establish exclusive ownership before execution.
"""
import argparse,json,math,os,signal,threading,time,traceback
from pathlib import Path
from contextlib import ExitStack
from .gold_v2_entry_hours import entry_pause_reason
from .gold_runtime_gate import EntryGate, gated_entry
from .broker import DeltaDemo
from .engine import Journal
from .gold_v2_episode import EpisodeJournal
from .gold_v2_controller import outstanding
from .gold_v2_runtime import config,owner_lock,bind_journal,verify_start,LOCK_ROOT
from .gold_v2_mark_controller import MarkController
from .gold_v2_mark_hybrid import observe_mark
from .gold_v2_mark_aggregation import collect
from .gold_v2_hybrid import MARK_SOURCE
from .chart_reference import ReferenceClient
from tradebot.market_data_v3 import public_client

VERSION="gold-v2-mark-runtime.1"
DATA_ROOT=Path("/var/lib/recover-trading/gold-v2-mark-execution")

class Loop:
    def __init__(self,controller,demo,reference,root,*,clock=time.time,entry_qa=False,adaptive_entry=False,entry_gate=None):
        self.entry_gate=entry_gate
        self.entry_qa=entry_qa
        self.adaptive_entry=adaptive_entry is True
        self.controller=controller;self.demo=demo;self.reference=reference
        self.root=Path(root);self.clock=clock;self.last_entry_boundary=None

    def cycle(self):
        now=int(self.clock());boundary=now//300*300
        snapshots=[]
        entry_scan=False
        stage="outstanding_check"
        event={"version":VERSION,"symbol":"XAUTUSD","mode":"demo_mark_execution",
               "execution_enabled":self.controller.enabled,"signal_source":MARK_SOURCE,
               "execution_effect":"demo_dispatch_possible_not_fill_confirmation" if self.controller.enabled else "none",
               "errors":{}}
        try:
            owned=outstanding(self.controller.episodes)
            if owned:
                # Owned exposure always has priority. Do not require production
                # data or macro services to reconcile existing exchange orders.
                bars=[]
                try:
                    bars=collect(lambda p:self.demo._request("GET","/v2/history/candles",params=p)["result"],
                                 "5m",300,boundary,750)
                except Exception as exc:event["errors"]["demo_history"]=type(exc).__name__
                result=self.controller.cycle({},bars,demo_as_of=now)
            elif (pause := entry_pause_reason(now)) is not None:
                result = {"status": "entry_scanning_paused", "pause_reason": pause}
                event["execution_effect"] = "none"
            elif boundary==self.last_entry_boundary:
                result={"status":"entry_boundary_already_observed"}
            else:
                entry_scan=True
                capture = {"capture": lambda bars, report: snapshots.append((bars, report))} if self.entry_qa else {}
                if self.adaptive_entry:capture["adaptive_entry"]=True
                if getattr(self.controller,"strategy_policy_path",None):capture["v22_entries"]=True
                stage="observe_mark"
                reference=observe_mark(self.demo,self.reference,now,**capture)
                report=reference["mark_report"]
                if report["status"]!="observed" or not report.get("candidates"):
                    result={"status":report["status"] if report["status"]!="observed" else "no_candidate"}
                    if report["status"]=="observed":self.last_entry_boundary=boundary
                else:
                    stage="reference_product"
                    p=self.reference.get("/v2/products/XAUTUSD")
                    if p.get("symbol")!="XAUTUSD" or type(p.get("id")) is not int or p["id"]<=0:
                        raise ValueError("wrong_reference_product")
                    stage="reference_ticker"
                    ticker=self.reference.ticker("XAUTUSD")
                    stage="entry_controller"
                    if self.entry_gate is None:
                        result=self.controller.cycle(reference,ref_ticker=ticker,reference_pid=p["id"])
                    else:
                        result=gated_entry(self.entry_gate,
                            lambda:self.controller.cycle(reference,ref_ticker=ticker,reference_pid=p["id"]),
                            lambda:{"status":"entry_scanning_paused","pause_reason":"protected_entry_gate"})
                        if result.get("pause_reason")=="protected_entry_gate":
                            event["execution_effect"]="none"
                    # Transient quote/network failures may retry inside the
                    # original freshness window; durable seeds prevent replay.
                    if result["status"] in ("entry_dispatch","entry_bar_already_reserved","conflicting_candidates",
                                            "conflicting_bracket_parameters","incompatible_bracket"):
                        self.last_entry_boundary=boundary
            if result.get("pause_reason"):
                event["pause_reason"] = result["pause_reason"]
            event["controller"]={k:result.get(k) for k in ("status","execution_status","management_status","attempted","post_entry_observation","entry_scoring","management_data_quality")}
        except Exception as exc:
            event["errors"]["cycle"]=type(exc).__name__
            frame=traceback.extract_tb(exc.__traceback__)[-1]
            event["errors"]["cycle_location"]=f"{stage}:{Path(frame.filename).name}:{frame.name}:{frame.lineno}"
            if self.controller.enabled:event["execution_effect"]="unknown_requires_reconciliation"
        event["timestamp"]=int(self.clock())
        if self.entry_qa and entry_scan:
            try:
                from .gold_v2_entry_qa import record
                record(self.root, boundary, now, event, snapshots[0] if snapshots else None)
            except Exception as exc:
                event["errors"]["entry_qa"]=type(exc).__name__
        tmp=self.root/"mark_execution_status.tmp"
        tmp.write_text(json.dumps(event,allow_nan=False),encoding="utf-8")
        tmp.replace(self.root/"mark_execution_status.json")
        return event

    def run(self,stop,interval):
        while not stop.is_set():
            started=time.monotonic()
            self.cycle()
            stop.wait(max(0,interval-(time.monotonic()-started)))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight",action="store_true")
    mode.add_argument("--execute-demo",action="store_true")
    p.add_argument("--legacy-gold-stopped",action="store_true")
    p.add_argument("--entry-qa",action="store_true",help="Journal entry conditions after each scan")
    p.add_argument("--adaptive-entry",action="store_true",help="Opt in to reviewed Gold V2.1 entry scoring")
    p.add_argument("--strategy-policy",help="Explicit reviewed V2.2 local strategy registry")
    p.add_argument("--entry-gate-commit")
    p.add_argument("--entry-gate-manifest")
    p.add_argument("--interval",type=float,default=15)
    args=p.parse_args()
    if args.strategy_policy and not args.adaptive_entry:p.error("strategy policy requires the existing adaptive entry path")
    if not math.isfinite(args.interval) or not 10<=args.interval<=60:p.error("interval must be 10 to 60 seconds")
    if args.execute_demo and not args.legacy_gold_stopped:p.error("verified Gold handoff required")
    if args.execute_demo and (not args.entry_gate_commit or not args.entry_gate_manifest):
        p.error("exact Gold gate release binding required")
    try:
        gate=EntryGate(args.entry_gate_commit,args.entry_gate_manifest) if args.execute_demo else None
        gold,btc,main_id,key,secret,allocation=config(os.environ)
        broker=DeltaDemo(key,secret)
        with owner_lock(LOCK_ROOT,gold),ExitStack() as stack:
            DATA_ROOT.mkdir(parents=True,exist_ok=True)
            orders=Journal(DATA_ROOT/"orders.sqlite");stack.callback(orders.close)
            episodes=EpisodeJournal(DATA_ROOT/"episodes.sqlite");stack.callback(episodes.close)
            bind_journal(orders,episodes,gold)
            state=verify_start(broker,gold,btc,main_id,episodes)
            if any(s.get("signal_provenance",{}).get("signal_source")!=MARK_SOURCE for _,s in outstanding(episodes)):
                raise ValueError("wrong_episode_source")
            print(json.dumps(state),flush=True)
            if args.preflight:return 0
            controller=MarkController(broker,orders,episodes,expected_account=gold,
                                      allocation_fraction=allocation,enabled=True,adaptive_entry=args.adaptive_entry,
                                      strategy_policy_path=args.strategy_policy)
            stop=threading.Event()
            for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:stop.set())
            Loop(controller,public_client(),ReferenceClient(),DATA_ROOT,entry_qa=args.entry_qa,
                 adaptive_entry=args.adaptive_entry,entry_gate=gate).run(stop,args.interval)
            return 0
    except Exception as exc:
        print(json.dumps({"version":VERSION,"status":"runtime_stopped","error":type(exc).__name__,
                          "execution_effect":"unknown_if_dispatch_previously_enabled" if args.execute_demo else "none"}),flush=True)
        return 1
if __name__=="__main__":raise SystemExit(main())
