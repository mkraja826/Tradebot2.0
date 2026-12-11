"""Offline reporting prototype; consumes normalized evidence, never controls entries.

The caller must verify account identity, closure and complete broker cash flows.
This module does not authenticate those claims or access a broker or live journal.
All cash flows are signed USD strings (fees negative, rebates positive).
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext

FAMILIES = (
    "mark_trend_pullback", "mark_swing_continuation", "mark_structure_breakout",
    "mark_volatility_expansion", "mark_vwap_mean_reversion", "mark_opening_range_breakout",
)
KINDS = {"realized_pnl", "fee", "funding"}


def amount(value):
    if not isinstance(value, str) or len(value) > 80:
        raise ValueError("invalid_amount")
    try:
        n = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("invalid_amount") from exc
    if not n.is_finite() or n.adjusted() > 18 or n.as_tuple().exponent < -18:
        raise ValueError("invalid_amount")
    return n


def report(episodes, events, *, account, start, end, expected_net=None, mode="executed"):
    """UTC epoch interval [start,end); report closed demo episodes only.

    Complete means normalized, verified closure and all cash flows including
    explicit confirmation of zero fees/funding if absent. No inference from
    missing records. Unique event IDs are account-scoped across all episodes.
    Expected net, if supplied, must use the identical closed-episode cohort.
    """
    if not isinstance(account, str) or not account or type(start) is not int or type(end) is not int or start >= end or mode not in ("executed", "shadow"):
        raise ValueError("invalid_report_scope")
    warnings = []
    by_id = {}
    bad = set()
    for row in episodes:
        if not isinstance(row, dict):
            warnings.append("invalid_episode")
            continue
        if row.get("account") != account or row.get("symbol") != "XAUTUSD" or row.get("environment") != "demo" or row.get("mode") != mode:
            continue
        eid = row.get("episode_id")
        if not isinstance(eid, str) or not eid:
            warnings.append("invalid_episode_id")
            continue
        if eid in by_id and by_id[eid] != row:
            bad.add(eid)
            warnings.append("conflicting_episode:" + eid)
        else:
            by_id[eid] = row
    cash = defaultdict(list)
    seen = {}
    for row in events:
        if not isinstance(row, dict):
            warnings.append("invalid_event")
            continue
        if row.get("account") != account or row.get("symbol") != "XAUTUSD" or row.get("environment") != "demo" or row.get("mode") != mode:
            continue
        eid, fid = row.get("episode_id"), row.get("event_id")
        if not isinstance(eid, str) or not eid:
            warnings.append("unattributed_event")
            continue
        if not isinstance(fid, str) or not fid:
            bad.add(eid)
            warnings.append("invalid_event_id:" + eid)
            continue
        try:
            if row.get("kind") not in KINDS or row.get("currency") != "USD":
                raise ValueError("invalid_cash_flow")
            n = amount(row.get("amount"))
        except (ValueError, TypeError):
            bad.add(eid)
            warnings.append("invalid_cash_flow:" + eid)
            continue
        key = (eid, row["kind"], n)
        if fid in seen:
            if seen[fid] != key:
                bad.update((eid, seen[fid][0]))
                warnings.append("conflicting_event:" + fid)
            continue
        seen[fid] = key
        if eid not in by_id:
            warnings.append("unattributed_event:" + fid)
        cash[eid].append((row["kind"], n))
    groups = {key: [] for key in (*FAMILIES, "historical_or_unknown")}
    with localcontext() as ctx:
        ctx.prec = 60
        for eid, row in sorted(by_id.items(), key=lambda item: (item[1].get("closed_at") if type(item[1].get("closed_at")) is int else -1, item[0])):
            if row.get("state") != "closed":
                continue
            closed = row.get("closed_at")
            if type(closed) is not int:
                warnings.append("invalid_close_time:" + eid)
                continue
            if not start <= closed < end:
                continue
            family = row.get("strategy_id")
            if family not in FAMILIES:
                family = "historical_or_unknown"
                warnings.append("unallocated_strategy:" + eid)
            if eid in bad or row.get("complete") is not True or not any(k == "realized_pnl" for k, _ in cash[eid]):
                warnings.append("financial_evidence_incomplete:" + eid)
                groups[family].append(None)
                continue
            parts = {kind:sum((n for k,n in cash[eid] if k==kind),Decimal(0)) for kind in KINDS}
            groups[family].append(dict(net=sum(parts.values(),Decimal(0)), **parts))
        metrics = {}
        all_values = []
        for family, values in groups.items():
            trades = [n for n in values if n is not None]
            known = [row["net"] for row in trades]
            all_values.extend(known)
            wins = sum(n > 0 for n in known)
            losses = sum(n < 0 for n in known)
            net = sum(known, Decimal(0))
            profit = sum((n for n in known if n>0),Decimal(0))
            loss = -sum((n for n in known if n<0),Decimal(0))
            equity = peak = drawdown = Decimal(0)
            for n in known:
                equity += n
                peak = max(peak,equity)
                drawdown = max(drawdown,peak-equity)
            metrics[family] = dict(closed_episodes=len(values), verified=len(known),
                unknown=len(values)-len(known), wins=wins, losses=losses,
                breakeven=len(known)-wins-losses,
                verified_net_pnl=str(net) if known else None,
                win_rate=str(Decimal(wins)/len(known)) if known else None,
                gross_pnl=str(sum((t["realized_pnl"] for t in trades),Decimal(0))) if known else None,
                fees=str(sum((t["fee"] for t in trades),Decimal(0))) if known else None,
                funding=str(sum((t["funding"] for t in trades),Decimal(0))) if known else None,
                profit_factor=str(profit/loss) if loss else None,
                profit_factor_status="defined" if loss else "no_losses" if known else "unavailable",
                expectancy=str(net/len(known)) if known else None,
                maximum_drawdown=str(drawdown) if known else None,
                statistics_basis="verified_closed_episodes",
                last_signal=None)
        total = sum(all_values, Decimal(0))
        if expected_net is not None:
            try:
                if amount(expected_net) != total:
                    warnings.append("net_pnl_discrepancy")
            except ValueError:
                warnings.append("invalid_comparison_total")
        return dict(symbol="XAUTUSD", environment="demo", currency="USD",
            start=start, end=end, mode=mode, strategies=metrics,
            verified_net_pnl=str(total) if all_values else None,
            warnings=sorted(set(warnings)), severity="warning" if warnings else "none",
            execution_effect="none")
