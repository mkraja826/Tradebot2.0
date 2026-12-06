"""Explicit BTCUSD funding attribution policy, not proof of ledger finality.

Reference: Delta Exchange India, Update on Funding Exchange Schedule for
Perpetual, https://www.delta.exchange/support/solutions?articleId=80001183756
BTCUSD snapshots at 00:00, 08:00, 16:00 UTC; posting can be delayed.
Observed demo rows are consistent with this schedule. A 15-minute observation
window is a provisional research guard, NOT a guaranteed posting deadline.
"""
from btc_v2_research.demo_broker_journal import stamp

INTERVAL_US = 8 * 3600 * 1_000_000
OBSERVATION_US = 15 * 60 * 1_000_000


def funding_effective_time(row, *, interval_seconds, schedule_verified):
    """Map an observed BTC funding credit/debit to one documented snapshot.

    Caller must independently verify this demo product's funding interval.
    Late or ambiguous rows are withheld, never silently assigned to a cycle.
    """
    if schedule_verified is not True or type(interval_seconds) is not int or interval_seconds != 28800:
        raise ValueError("funding_schedule_unverified")
    if (row.get("transaction_type")!="funding" or row.get("product_id")!=84 or
            row.get("meta_data",{}).get("product_symbol")!="BTCUSD"):
        raise ValueError("funding_scope_mismatch")
    posted=stamp(row["created_at"])
    effective=posted//INTERVAL_US*INTERVAL_US
    if effective<=0 or posted-effective>OBSERVATION_US:
        raise ValueError("funding_posting_outside_observation_window")
    return effective


def expected_holding_cycles(*, opened_us, closed_us, interval_seconds, schedule_verified):
    """Enumerate snapshots strictly within a proven non-overlapping position.

    Exact boundary fills are ambiguous on asynchronous exchange systems.
    The returned cycles do not assert that a nonzero payment is expected.
    """
    if (schedule_verified is not True or type(interval_seconds) is not int or interval_seconds!=28800 or
            type(opened_us) is not int or type(closed_us) is not int or
            not 0<opened_us<closed_us or closed_us-opened_us>7*86400*1_000_000):
        raise ValueError("funding_holding_interval_unverified")
    if opened_us%INTERVAL_US==0 or closed_us%INTERVAL_US==0:
        raise ValueError("funding_boundary_fill_ambiguous")
    first=(opened_us//INTERVAL_US+1)*INTERVAL_US
    return tuple(range(first,closed_us,INTERVAL_US))


def observation_status(*, cycles, observed_effective_times, now_us):
    """Explicitly report missing/duplicate observations, not settlement finality."""
    if type(now_us) is not int or now_us<=0:
        raise ValueError("invalid_observation_time")
    expected=set(cycles); observed=set(observed_effective_times)
    if len(expected)!=len(cycles) or len(observed)!=len(observed_effective_times):
        return {"status":"ambiguous_duplicate_cycle","posting_finality_verified":False}
    if not observed.issubset(expected):
        return {"status":"unexpected_funding_cycle","posting_finality_verified":False}
    if any(now_us<c+OBSERVATION_US for c in expected):
        return {"status":"observation_window_open","posting_finality_verified":False}
    missing=expected-observed
    return {"status":"missing_or_zero_funding_unverified" if missing else "observed_cycle_match",
            "expected_cycles":len(expected),"observed_cycles":len(observed),
            "missing_cycles":len(missing),"posting_finality_verified":False}


def audit_episode_cycles(*, episode, fills, wallet_window, interval_seconds, schedule_verified):
    """Conservative coverage check, not a finality assertion.

    Requires one matching ledger row per expected cycle; zero-rate and delayed
    post-close observations must be independently resolved by the provider.
    """
    try:
        opened=min(f["filled_at_us"] for f in fills if f["order_id"]==episode["entry_order_id"])
        closed=max(f["filled_at_us"] for f in fills if f["order_id"] in episode["exit_order_ids"])
        cycles=expected_holding_cycles(opened_us=opened,closed_us=closed,
            interval_seconds=interval_seconds,schedule_verified=schedule_verified)
        observed=[]
        for row in wallet_window["rows"]:
            if row.get("transaction_type")!="funding":
                continue
            posted=stamp(row["created_at"])
            if episode["start_us"]<=posted<=episode["end_us"]:
                observed.append(funding_effective_time(row,interval_seconds=interval_seconds,
                                                      schedule_verified=schedule_verified))
        status=observation_status(cycles=cycles,observed_effective_times=observed,
                                 now_us=wallet_window["end_us"])
        return status["status"]=="observed_cycle_match"
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):
        return False
