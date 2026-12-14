"""M22 read-only closed-trade review from the M17 demo learning ledger.

Metrics are retrospective evidence, not proof of entry signal quality or
actual adaptive order execution. No settings, learning-ledger or order writes.
"""
from contextlib import closing
from pathlib import Path
import json
import sqlite3
from .contracts import finite
from .strategy_memory import APP_ID, SCHEMA, COLS, OWNERS, scope
from .strategy_analytics import validate_window, valid_row, warnings_for, LABELS, EPS
from .profit_retention import POLICIES

VERSION="gold-v23-trade-review.1"
FOCUS=dict(zip(OWNERS,(
    "Review trend alignment and pullback structure against the original completed bars.",
    "Review impulse freshness, retracement and momentum at entry.",
    "Review breakout acceptance, retest evidence and range re-entry.",
    "Review compression freshness, expansion follow-through and cost-adjusted target.",
    "Review reversal confirmation, equilibrium distance and adverse trend acceleration.",
    "Review reference session timing, range acceptance and follow-through.",
)))

def review_row(r):
    if not valid_row(r) or not isinstance(r["trade_id"],str) or not r["trade_id"].strip():
        raise ValueError("invalid_trade_record")
    w=set(warnings_for(r))
    s=r["side"]; units=r["contracts"]*r["contract_units"]
    fill=r["entry_fill"]; close=r["exit_fill"]; net=r["net"]; risk=r["risk"]
    samples=r["samples"]; peak=r["peak_net"]; policy=POLICIES[r["family"]]
    setup=None
    try:
        setup=json.loads(r["setup_identity"])
        if not ((r["family"]==next(iter(OWNERS)) and isinstance(setup,str) and setup.strip())
                or (r["family"]!=next(iter(OWNERS)) and type(setup) is int and setup>0)):
            raise ValueError("bad_setup")
    except (ValueError,TypeError):
        setup=None;w.add("invalid_setup_identity")
    boundary=r["boundary"]
    if type(boundary) is not int or not 0<boundary<=r["opened_at"]:
        boundary=None;w.add("invalid_entry_boundary")
    entry=None;sl=None;tp=None
    pe,stop,target,atr,reward=(r[k] for k in ("planned_entry","initial_stop","initial_target","entry_atr","planned_net_reward"))
    if (finite(pe,stop,target,atr,reward) and min(pe,stop,target,atr,reward)>0
        and s*(pe-stop)>0 and s*(target-pe)>0 and s*(fill-stop)>0 and s*(target-fill)>0):
        adverse=s*(fill-pe)
        sd=s*(fill-stop)*units
        td=s*(target-fill)*units
        values=(adverse,sd,td,adverse*units,adverse/atr,reward/risk)
        if all(finite(v) for v in values) and min(sd,td)>0:
            entry=dict(planned_entry=pe,actual_fill=fill,adverse_slippage_price=adverse,
                adverse_slippage_usd=adverse*units,adverse_slippage_atr=adverse/atr,
                planned_net_reward_usd=reward,planned_reward_to_modeled_risk=reward/risk,
                entry_atr=atr,entry_delay_seconds=None if boundary is None else r["opened_at"]-boundary,
                execution_quality="adverse_fill" if adverse>EPS else "favorable_fill" if adverse<-EPS else "at_plan",
                signal_quality="not_available_from_compact_ledger")
            excursions_ok="excursion_mismatch" not in w
            sl=dict(initial_price=stop,gross_distance_usd=sd,
                mae_to_initial_stop=r["mae"]/sd if excursions_ok else None,
                initial_level_reached_in_recorded_excursion=r["mae"]+EPS>=sd if excursions_ok else None,
                exit_at_or_beyond_initial_level=s*(close-stop)<=EPS,
                adaptive_effectiveness="unverified_no_amendment_history")
            tp=dict(initial_price=target,gross_distance_usd=td,
                mfe_to_initial_target=r["mfe"]/td if excursions_ok else None,
                initial_level_reached_in_recorded_excursion=r["mfe"]+EPS>=td if excursions_ok else None,
                exit_at_or_beyond_initial_level=s*(close-target)>=-EPS,
                adaptive_effectiveness="unverified_no_amendment_history")
    if entry is None: w.add("invalid_initial_plan")
    capture=None;giveback=None
    if "excursion_mismatch" not in w:
        giveback=max(0.,peak-net)
        capture=net/peak if peak>EPS else None
    label=r["label"] if isinstance(r["label"],str) else None
    reason=r["exit_reason"] if isinstance(r["exit_reason"],str) and r["exit_reason"].strip() else None
    if reason is None: w.add("missing_exit_reason")
    feedback=[FOCUS[r["family"]]]
    if samples==0: feedback.append("Collect quote observations before judging intratrade retention or bracket reach.")
    if entry and entry["execution_quality"]=="adverse_fill":
        feedback.append("Inspect entry execution price and delay; do not infer poor signal quality from slippage alone.")
    if "loss_label_mismatch" not in w and net<0:
        feedback.append({
            "cost_erosion":"Review round-trip cost relative to planned reward.",
            "positive_peak_giveback":"Review the originating strategy's profit-protection decisions.",
            "strategy_invalidation":"Review the failed setup and originating invalidation evidence.",
            "no_followthrough":"Review time-exit and setup follow-through evidence.",
            "protective_stop_loss":"Review initial stop distance against observed adverse excursion.",
            "unclassified_loss":"Obtain exit and setup evidence before attributing the loss.",
        }.get(label,"Review loss evidence."))
    if capture is not None and giveback/peak>=policy.giveback_fraction:
        feedback.append("Observed net giveback exceeds this strategy's research threshold; inspect exit evidence.")
    if w: feedback.append("Resolve evidence warnings before drawing conclusions; no automatic parameter updates.")
    feedback.append("Compare with other trades of the same strategy/version and regime in replay.")
    return dict(trade_id=r["trade_id"],family=r["family"],version=r["version"],side="long" if s==1 else "short",
        setup_identity=setup,regime=r["regime"],opened_at=r["opened_at"],closed_at=r["closed_at"],
        duration_seconds=r["closed_at"]-r["opened_at"],contracts=r["contracts"],contract_units=r["contract_units"],
        entry_fill=fill,exit_fill=close,entry_quality=entry,stop_review=sl,target_review=tp,
        financial=dict(recorded_gross_usd=r["gross"],recorded_net_usd=net,entry_fee_usd=r["entry_fee"],
            exit_fee_usd=r["exit_fee"],funding_usd=r["funding"],modeled_initial_risk_usd=risk,net_r=net/risk),
        exit_review=dict(recorded_reason=reason,loss_classification=label,
            quote_samples=samples,mfe_usd=r["mfe"],mae_usd=r["mae"],peak_net_usd=peak,
            capture_fraction=capture,giveback_usd=giveback,
            giveback_fraction=giveback/peak if capture is not None else None,
            actual_adaptive_exit_effectiveness="unverified_no_amendment_history"),
        learning_feedback=feedback,warnings=[dict(code=x,severity="warning") for x in sorted(w)],
        execution_effect="none")

def validate_filters(*,start,end,as_of,family=None,regime=None,outcome=None,loss_label=None,trade_id=None,before_at=None,before_id=None,limit=25):
    validate_window(start,end,as_of,family,regime)
    if (outcome not in (None,"win","loss","breakeven")
        or loss_label is not None and loss_label not in LABELS
        or type(limit) is not int or not 1<=limit<=100
        or trade_id is not None and (not isinstance(trade_id,str) or not 1<=len(trade_id)<=256)
        or (before_at is None)!=(before_id is None)
        or before_at is not None and (type(before_at) is not int or not start<=before_at<end
            or not isinstance(before_id,str) or not 1<=len(before_id)<=256)):
        raise ValueError("invalid_review_filter")

class Reviews:
    def __init__(self,path,*,account_id,environment,symbol):
        self.account=scope(account_id,environment,symbol)
        self.path=Path(path).absolute()
    def report(self,*,start,end,as_of,family=None,regime=None,outcome=None,loss_label=None,
               trade_id=None,before_at=None,before_id=None,limit=25):
        validate_filters(start=start,end=end,as_of=as_of,family=family,regime=regime,outcome=outcome,loss_label=loss_label,trade_id=trade_id,before_at=before_at,before_id=before_id,limit=limit)
        if self.path.is_symlink() or not self.path.is_file():
            raise OSError("learning_ledger_unavailable")
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
            db.row_factory=sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            if (db.execute("PRAGMA application_id").fetchone()[0]!=APP_ID
                or db.execute("PRAGMA user_version").fetchone()[0]!=SCHEMA):
                raise ValueError("foreign_or_unsupported_ledger")
            row=db.execute("SELECT account,environment,symbol FROM scope WHERE id=1").fetchone()
            if row is None or tuple(row)!=(self.account,"delta_india_demo","XAUTUSD"):
                raise ValueError("ledger_scope_mismatch")
            clauses=["closed_at>=?","closed_at<?","closed_at<=?"];args=[start,end,as_of]
            for col,val in (("family",family),("regime",regime),("label",loss_label),("trade_id",trade_id)):
                if val is not None: clauses.append(col+"=?");args.append(val)
            if outcome: clauses.append({"win":"net>0","loss":"net<0","breakeven":"net=0"}[outcome])
            if before_at is not None:
                clauses.append("(closed_at<? OR (closed_at=? AND trade_id<?))")
                args.extend((before_at,before_at,before_id))
            raw=db.execute("SELECT "+",".join(COLS)+" FROM learning WHERE "+" AND ".join(clauses)+
                " ORDER BY closed_at DESC,trade_id DESC LIMIT ?",args+[limit+1]).fetchall()
            rows=[];skipped=0
            for r in raw[:limit]:
                try:
                    item=review_row(r)
                    json.dumps(item,allow_nan=False)
                    rows.append(item)
                except (ValueError,TypeError,ArithmeticError):
                    skipped+=1
            cursor=None
            if len(raw)>limit:
                r=raw[limit-1]
                cursor=dict(before_at=r["closed_at"],before_id=r["trade_id"])
            return dict(version=VERSION,environment="delta_india_demo",symbol="XAUTUSD",currency="USD",
                source="m17_closed_trade_ledger",as_of=as_of,start=start,end=end,
                status="warnings" if skipped or any(r["warnings"] for r in rows) else "available" if rows else "no_records",
                reviews=rows,next_cursor=cursor,skipped_records=skipped,
                warnings=[dict(code="invalid_record_excluded",count=skipped,severity="warning")] if skipped else [],
                execution_effect="none",runtime_connected=False,broker_verified=False)

