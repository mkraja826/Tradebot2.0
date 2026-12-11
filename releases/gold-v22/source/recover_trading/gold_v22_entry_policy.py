"""Opt-in Gold entry-policy reader. No dashboard API, broker or management access.

A shared, protected, non-replaced SQLite file is required. The existing registry
writer uses BEGIN IMMEDIATE; hold the same lock through the entry attempt.
Do not initialize a missing policy or silently revert to default modes.
"""
import sqlite3
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path

VERSION = "gold-v22-policy.1"
RETAINED = frozenset(("mark_trend_pullback","mark_swing_continuation","mark_structure_breakout"))
NEW = frozenset(("mark_volatility_expansion","mark_vwap_mean_reversion","mark_opening_range_breakout"))
EXCLUDED = frozenset(("mark_breakout_retest","mark_range_rejection","mark_rsi_reversal"))


class PolicyUnavailable(ValueError):
    pass


def validate(snapshot):
    if (not isinstance(snapshot,dict) or snapshot.get("version") != VERSION
            or type(snapshot.get("revision")) is not int or snapshot["revision"] < 0
            or not isinstance(snapshot.get("modes"),dict)):
        raise PolicyUnavailable("invalid_policy")
    modes = snapshot["modes"]
    if (set(modes) != RETAINED | NEW
            or any(v not in ("enabled","shadow","paused") for v in modes.values())
            or any(modes[k] == "enabled" for k in NEW)):
        raise PolicyUnavailable("invalid_policy")
    return snapshot


@contextmanager
def hold_policy(path):
    """Serialize against registry changes during an entry attempt.

    This guards the local transaction, not replacement of the database file.
    Trusted provisioning and filesystem permissions are separate requirements.
    Exceptions from the entry body are not converted into policy failures.
    """
    db = None
    try:
        try:
            uri = Path(path).resolve(strict=True).as_uri() + "?mode=rw"
            db = sqlite3.connect(uri,uri=True,timeout=1,isolation_level=None)
            db.execute("BEGIN IMMEDIATE")
            heads = db.execute("SELECT version,revision FROM policy WHERE id=1").fetchall()
            rows = db.execute("SELECT family,value FROM mode").fetchall()
            if len(heads) != 1 or len(rows) != 6:
                raise PolicyUnavailable("invalid_policy")
            snapshot = validate(dict(version=heads[0][0],revision=heads[0][1],modes=dict(rows)))
        except (OSError,sqlite3.Error,TypeError,RuntimeError) as exc:
            raise PolicyUnavailable("policy_unavailable") from exc
        yield snapshot
    finally:
        if db is not None:
            db.close()


def project_reference(reference,snapshot):
    """Preserve the original envelope, dropping only non-enabled families.

    New families never reach the existing scorer. No new scoring rule.
    The original reference is not changed. The existing planner remains
    responsible for source, model, quote, timeframe and bracket validation.
    """
    modes = validate(snapshot)["modes"]
    report = reference.get("mark_report") if isinstance(reference,dict) else None
    if not isinstance(report,dict) or not isinstance(report.get("candidates"),list):
        raise PolicyUnavailable("invalid_candidate_report")
    active = []
    for row in report["candidates"]:
        if (not isinstance(row,dict) or not isinstance(row.get("family"),str)
                or row["family"] not in RETAINED | NEW | EXCLUDED
                or row.get("direction") not in ("LONG","SHORT")):
            raise PolicyUnavailable("invalid_candidate_report")
        if row["family"] in RETAINED and modes[row["family"]] == "enabled":
            active.append(deepcopy(row))
    projected = deepcopy(reference)
    projected["mark_report"]["candidates"] = active
    projected["mark_report"]["conflicting_directions"] = len({r["direction"] for r in active}) > 1
    projected["mark_report"].pop("entry_scoring",None)
    return projected
