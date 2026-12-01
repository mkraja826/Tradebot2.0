"""Validated ingestion contracts; no claim of an active upstream provider."""
import math
from datetime import date

EVENTS = frozenset(("CPI","PPI","PCE","NFP","FOMC","GDP"))

def upcoming(rows, now, horizon=86400):
    if not math.isfinite(now) or not 0<horizon<=604800:
        raise ValueError("invalid_window")
    events={}
    for row in rows:
        if row.get("kind") not in EVENTS or row.get("schedule_verified") is not True:
            continue
        stamp=float(row["scheduled_at"])
        observed=float(row["available_at"])
        if not all(map(math.isfinite,(stamp,observed))) or not observed<=now<=stamp<=now+horizon:
            continue
        if not row.get("source_url"):
            continue
        events[(row["kind"],stamp)]=dict(row)
    return sorted(events.values(),key=lambda r:r["scheduled_at"])

def etf_observation(rows, now, expected_funds):
    """Only aggregate complete, explicitly reported daily net USD flows."""
    expected=set(expected_funds)
    if not expected:
        return None
    grouped={}
    for row in rows:
        if row.get("fund") not in expected or row.get("reported") is not True:
            continue
        day=date.fromisoformat(row["session_date"])
        published=float(row["available_at"])
        flow=float(row["net_flow_usd"])
        if not all(map(math.isfinite,(published,flow))) or not 0<=now-published<=7*86400:
            continue
        if not row.get("source_url"):
            continue
        group=grouped.setdefault(day,{})
        previous=group.get(row["fund"])
        if previous is None or published>previous[0]:
            group[row["fund"]]=(published,flow)
    for day in sorted(grouped,reverse=True):
        group=grouped[day]
        if set(group)==expected:
            return dict(session_date=day.isoformat(),available_at=max(v[0] for v in group.values()),
                        net_flow_usd=sum(v[1] for v in group.values()),fund_count=len(group),
                        universe_complete=True, historical_backtest_eligible=False)
    return None
