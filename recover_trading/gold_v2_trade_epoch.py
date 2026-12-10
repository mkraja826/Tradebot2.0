"""Read-only Gold demo reporting epochs; never reset execution ownership.

Use a consistent, offline EpisodeJournal snapshot. A reporting cutoff is not
a broker checkpoint, trading authorization, or a journal migration.
"""
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

SYMBOL = "XAUTUSD"
TERMINAL = {"closed", "terminal_no_fill", "terminal_no_submission"}


def _classify(result, cid):
    if result is None:
        return "unobserved", False, False
    if not isinstance(result, dict) or result.get("symbol") != SYMBOL:
        raise ValueError("invalid_observation_scope")
    if result.get("execution_effect") != "none":
        raise ValueError("invalid_observation_effect")
    status = result.get("status")
    if not isinstance(status, str):
        raise ValueError("invalid_observation_status")
    if status in ("closed", "owned_open"):
        fills = result.get("fill_ids")
        if (not isinstance(fills, list) or not fills
                or any(not isinstance(f, str) or not f for f in fills)
                or len(set(fills)) != len(fills)):
            return "fill_evidence_unverified", False, False
        if status == "closed" and (type(result.get("size")) is not int
                                   or result["size"] != 0):
            return "fill_evidence_unverified", False, False
        if status == "owned_open" and (
                result.get("client_id") != cid
                or type(result.get("size")) is not int or result["size"] == 0
                or type(result.get("initial_filled_size")) is not int
                or result["initial_filled_size"] <= 0):
            return "fill_evidence_unverified", False, False
        return status, True, status == "closed"
    if status == "terminal_no_fill":
        if result.get("fill_ids") != [] or result.get("size") != 0:
            return "fill_evidence_unverified", False, False
        return status, False, True
    if status == "terminal_no_submission":
        return status, False, True
    return status, False, False


def project_trade_epoch(rows, *, start_utc, account_id):
    """Number journal-observed filled episodes in a new reporting window.

    Rows are (client_id, seed JSON, latest observation JSON or None). The
    pre-submission flat observation is the epoch anchor. Older episodes remain
    visible as historical counts, including unresolved or carry-in episodes.
    Do not assign later numbers while an earlier episode has unknown outcome.
    Results reflect the local snapshot, not independent broker verification.
    """
    if type(start_utc) is not int or start_utc <= 0:
        raise ValueError("invalid_epoch_start")
    if not isinstance(account_id, str) or not account_id.isdigit():
        raise ValueError("invalid_account_scope")
    prepared = []
    seen = set()
    boundaries = set()
    for cid, seed_raw, result_raw in rows:
        seed = json.loads(seed_raw)
        if (not isinstance(seed, dict) or not isinstance(cid, str) or not cid
                or cid in seen or seed.get("client_id") != cid
                or seed.get("symbol") != SYMBOL
                or seed.get("account_id") != account_id
                or seed.get("flat_verified") is not True):
            raise ValueError("invalid_or_duplicate_episode_scope")
        boundary = seed.get("signal_boundary")
        anchor = seed.get("flat_observed_at")
        if (type(boundary) is not int or boundary <= 0 or boundary % 300
                or boundary in boundaries or type(anchor) not in (int, float)
                or (type(anchor) is float and not math.isfinite(anchor))
                or anchor < boundary):
            raise ValueError("invalid_or_duplicate_episode_anchor")
        seen.add(cid)
        boundaries.add(boundary)
        result = None if result_raw is None else json.loads(result_raw)
        status, filled, terminal = _classify(result, cid)
        prepared.append((anchor, boundary, cid, status, filled, terminal))

    historical = historical_unresolved = count = pending = 0
    prefix_known = True
    current = []
    for anchor, boundary, cid, status, filled, terminal in sorted(prepared):
        if anchor < start_utc:
            historical += 1
            historical_unresolved += int(not terminal)
            continue
        number = None
        if not filled and not terminal:
            prefix_known = False
            pending += 1
        if filled and prefix_known:
            count += 1
            number = count
        current.append({"client_id": cid, "anchor_utc": anchor,
                        "journal_status": status, "trade_number": number})
    return {
        "symbol": SYMBOL, "start_utc": start_utc,
        "historical_episode_count": historical,
        "historical_unresolved_count": historical_unresolved,
        "current_unresolved_outcome_count": pending,
        "numbered_trade_count": count,
        "numbering_complete": prefix_known,
        "episodes": current,
        "basis": "local_journal_snapshot_only",
        "execution_effect": "none",
        "trading_authorized": False,
    }


def read_trade_epoch(snapshot_path, *, start_utc, account_id):
    """Read an offline SQLite snapshot without creating or modifying it."""
    path = Path(snapshot_path).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("""
            SELECT e.client_id, e.seed, o.result
            FROM gold_v2_episodes AS e
            LEFT JOIN gold_v2_episode_observations AS o
              ON o.client_id = e.client_id
              AND o.observed_at = (
                SELECT MAX(x.observed_at)
                FROM gold_v2_episode_observations AS x
                WHERE x.client_id = e.client_id
              )
        """).fetchall()
    return project_trade_epoch(rows, start_utc=start_utc, account_id=account_id)
