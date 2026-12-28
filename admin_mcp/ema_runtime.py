"""Bounded Admin observations. No broker credentials or trading permissions."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

from ema_package import ARCHIVE_SHA, COMMIT, TREE_SHA, tree_digest
from typing import NamedTuple

UNIT = "recover-gold-clean-ema.service"
CURRENT = Path("/opt/recover-gold/clean-current")
RELEASE = CURRENT.parent / "clean-releases" / (COMMIT + "-standalone")
class ReleaseProfile(NamedTuple):
    commit: str
    manifest: str
    tree: str
    strategy: str
    file_limit: int
    manifest_kind: str

LEGACY_PROFILE = ReleaseProfile(COMMIT, ARCHIVE_SHA, TREE_SHA, "ema_multiframe", 76, "admin_review_archive")
V42_PROFILE = ReleaseProfile(
    "4c98e9b6fbd1cca8db07e85f04a914c5408c1668",
    "3b4981b3124dfdfa0155b22c94e4ef23dc5e893050195b9431ee221c9ef1e20c",
    "f2d3ebf48d8b905f5cb8aa64c63a358a7750b4a606ca67405f25dede9398265f",
    "ema_multiframe_volumatic_v42", 79, "ema_release_manifest")
REVIEW_PROFILE = V42_PROFILE

def release_path(profile):
    return CURRENT.parent / "clean-releases" / (profile.commit + "-standalone")

def profile_for_path(path):
    return next((p for p in (LEGACY_PROFILE,V42_PROFILE) if path == release_path(p)),None)

def active_profile():
    try:
        return profile_for_path(CURRENT.resolve(strict=True))
    except (OSError,RuntimeError):
        return None

REPORTS = Path("/var/lib/recover-ema-reporting")
# The 24x7 deployment retained an earlier entry-policy identity. Display it
# as a discrepancy only. Never use its pause flag as a current authorization.
PREVIOUS_ENTRY = ("9b0119d3bdcac87f9e8e0addabfae4b2ac472440",
                  "75ce0445b0f61d1742156e67d0db85902a7bffa15b65fd12befaba2ee50b7b70")
ENTRY = Path("/var/lib/recover-gold-clean-control/entry.json")
SCOPE = dict(symbol="XAUTUSD", environment="delta_india_demo", execution_effect="none")


def require(ok):
    if not ok:
        raise ValueError("Unverified EMA observation")


def trusted(path, uid, limit, profile=LEGACY_PROFILE):
    release = release_path(profile)
    require(path.resolve(strict=True) == path)
    for parent in path.parents:
        st = parent.stat()
        require(st.st_uid in (0, uid) and not st.st_mode & 0o002)
        if st.st_mode & 0o020:
            # git archive creates 0775 subdirectories. Only allow root:root
            # inside this exact release, subject to the complete tree digest.
            require(uid == st.st_uid == st.st_gid == 0 and release in parent.parents)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        st = os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid == uid and st.st_nlink == 1
                and not st.st_mode & 0o002 and st.st_size <= limit)
        # Archive files are root:root 0664/0775. Their bytes must also match TREE_SHA.
        if st.st_mode & 0o020:
            require(uid == st.st_gid == 0 and release in path.parents)
        raw = f.read(limit + 1)
        require(len(raw) == st.st_size)
        return raw


def inventory_matches(profile=None):
    try:
        profile = active_profile() if profile is None else profile
        require(profile in (LEGACY_PROFILE,V42_PROFILE))
        release = release_path(profile)
        require(CURRENT.resolve(strict=True) == release)
        import grp, pwd
        require(not set(grp.getgrgid(0).gr_mem).difference({"root"}))
        require(not any(u.pw_gid == 0 and u.pw_uid != 0 for u in pwd.getpwall()))
        files = {}
        for p in release.rglob("*"):
            require(not p.is_symlink())
            if p.is_dir() or ("__pycache__" in p.parts and p.suffix == ".pyc"):
                continue
            require(len(files) < profile.file_limit)
            files[p.relative_to(release).as_posix()] = hashlib.sha256(trusted(p, 0, 2**20, profile)).hexdigest()
        return tree_digest(files) == profile.tree
    except (OSError, ValueError, RuntimeError):
        return False


def service():
    raw = subprocess.check_output(
        ["/usr/bin/systemctl", "show", UNIT, "-p",
         "ActiveState,SubState,MainPID,NRestarts,WorkingDirectory,ActiveEnterTimestamp"],
        text=True, timeout=4, stderr=subprocess.DEVNULL)
    return dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)


def fresh(timestamp, now):
    return type(timestamp) in (int, float) and 0 <= now - timestamp <= 60


def label(value):
    require(isinstance(value, str) and re.fullmatch("[A-Za-z0-9_]{1,64}", value))
    return value


def amount(value):
    require(isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,20}(\.[0-9]{1,24})?", value))
    return value


def broker(data, now):
    b = data["broker"]
    require(data["broker_available"] is True and b["account_verified"] is True
            and b["orders_complete"] is True and all(b[k] == v for k, v in SCOPE.items())
            and fresh(b["observed_at"], now))
    n, count = b["signed_contracts"], b["open_order_count"]
    require(type(n) is int and type(count) is int and count >= 0)
    require(b["position_state"] == ("flat" if not n else "long" if n > 0 else "short"))
    values = {k: amount(b[k]) for k in ("equity_usd", "available_margin_usd",
                                        "configured_leverage", "mark_price")}
    return dict(values, observed_at=b["observed_at"], account_verified=True,
                position_state=b["position_state"], signed_contracts=n,
                open_order_count=count, orders_complete=True)


def validate(data, gate, now, profile=LEGACY_PROFILE, review_profile=None, pid=None):
    review_profile = profile if review_profile is None else review_profile
    require(all(data[k] == v for k, v in SCOPE.items()))
    require(data["schema"] == "recover.gold.ema.reporting.1" and data["engine"] == "Clean Gold EMA"
            and data["strategy"] == profile.strategy and data["runtime_fresh"] is True)
    if profile == V42_PROFILE or "runtime_commit" in data:
        require(data["runtime_commit"] == profile.commit and data["runtime_manifest"] == profile.manifest
                and type(data["runtime_pid"]) is int and data["runtime_pid"] > 0
                and (pid is None or data["runtime_pid"] == pid))
    generated = data["generated"]
    age = data["heartbeat_age_seconds"]
    require(fresh(generated, now) and type(age) in (int, float) and 0 <= age <= 60
            and fresh(generated - age, now))
    require(gate["symbol"] == "XAUTUSD" and gate["environment"] == "demo"
            and (gate["commit_sha"], gate["manifest_sha256"]) in ((COMMIT, ARCHIVE_SHA), (V42_PROFILE.commit,V42_PROFILE.manifest), PREVIOUS_ENTRY)
            and type(gate["paused"]) is bool and gate["version"] == 1)
    runtime_bound = (gate["commit_sha"], gate["manifest_sha256"]) == (profile.commit,profile.manifest)
    bound = runtime_bound and profile == review_profile
    status = label(data["controller"]["status"])
    require(type(data["orders"]) is list and type(data["errors"]) is list)
    journal = []
    for o in data["orders"][:20]:
        require(re.fullmatch(r"\d{4}-\d{2}-\d{2}", o["ny_date"]))
        journal.append(dict(ny_date=o["ny_date"], state=label(o["state"])))
    result = dict(runtime_fresh=True, snapshot_time=generated, runtime_age_seconds=now-generated+age,
                  controller_status=status, reported_controller_status=status,
                  entry_pause_state=("paused" if gate["paused"] else "unpaused") if bound else "unverified",
                  entry_record=dict(commit=gate["commit_sha"], manifest_sha256=gate["manifest_sha256"],
                                    paused=gate["paused"], matches_runtime_release=runtime_bound, matches_review_binding=bound),
                  reported_blocker=None if bound else "entry_release_mismatch",
                  journal_scope="entry order states only, not position closure",
                  errors=[label(e) for e in data["errors"][:8]], execution_journal=journal,
                  broker_available=False, broker_position_state="unverified",
                  recorded_order_count=len(data["orders"]), reconciliation_summary_fresh=False)
    try:
        b = broker(data, now)
        result.update(broker=b, broker_available=True, broker_position_state=b["position_state"],
                      protection_verified=False,
                      position_without_visible_orders=bool(b["signed_contracts"] and not b["open_order_count"]))
    except (KeyError, TypeError, ValueError):
        pass
    return result


def detail(data, pid, basic, now, profile=LEGACY_PROFILE):
    """Project only known fields from a separately timestamped reporting observation."""
    require(all(data[k] == v for k, v in SCOPE.items()))
    require(data["pid"] == pid and data["commit"] == profile.commit and data["manifest"] == profile.manifest
            and data["product_id"] == 181689 and fresh(data["generated"], now)
            and fresh(data["heartbeat"], now) and data["heartbeat"] <= data["generated"]
            and type(data["session_open"]) is bool and type(data["bar_open"]) is int
            and re.fullmatch(r"\d{4}", data["account_suffix"]))
    require(basic["broker_available"] and data["contracts"] == basic["broker"]["signed_contracts"])
    result = {k: data[k] for k in ("generated","heartbeat","session_open","product_id","account_suffix","bar_open")}
    result.update(decision=label(data["decision"]), indicator_source="read_only_recalculation",
                  history_scope="XAUTUSD demo fills since process startup, not strategy attribution",
                  nested_decision_reason=None)
    for k in ("balance_usd","contract_size","tick_size","atr15m","multiplier","commission_usd",
              "gross_fill_pnl_usd","after_commission_usd","fixed_stop_distance"):
        if k in data:
            result[k] = amount(data[k])
    if "ema50" in data:
        result["close_and_ema50"] = {k: [amount(data["ema50"][k][i]) for i in (0, 1)]
                                     for k in ("15m","1h","4h")}
        require(data["alignment"] in ("long","short","neutral"))
        result["alignment"] = data["alignment"]
    for k in ("market_error","orders_error","fills_error","journal_error"):
        if k in data:
            result[k] = label(data[k])
    for k in ("since","fill_count","active_count"):
        if k in data:
            require(type(data[k]) is int and data[k] >= 0)
            result[k] = data[k]
    if "active_count" in data:
        require(data["active_count"] == basic["broker"]["open_order_count"])
    if "last_entry" in data:
        entry = data["last_entry"]
        require(entry["side"] in ("buy", "sell"))
        result["last_entry"] = dict(side=entry["side"], order_state=label(entry["order_state"]),
                                    filled=amount(entry["filled"]), average_fill=amount(entry["average_fill"]),
                                    requested_stop=amount(entry["requested_stop"]),
                                    requested_target=amount(entry["requested_target"]),
                                    active_protection_verified=False)
    if "position" in data:
        result["position"] = {k: amount(data["position"][k]) for k in
                              ("size","entry_price","realized_pnl","unrealized_pnl","liquidation_price")
                              if k in data["position"]}
    for key, count in (("active","active_count"),("fills","fill_count")):
        if key not in data:
            continue
        require(type(data[key]) is list and len(data[key]) == min(20, result[count]))
        result[key] = []
        for row in data[key]:
            clean = {k: label(row[k]) for k in ("side","order_type","stop_order_type","state") if k in row}
            clean.update({k: amount(row[k]) for k in ("size","price","stop_price","limit_price","commission")
                          if k in row})
            if "created_at" in row:
                require(re.fullmatch(r"[0-9T:Z.+-]{10,40}", row["created_at"]))
                clean["created_at"] = row["created_at"]
            result[key].append(clean)
    return result


def report(tool):
    base = dict(SCOPE, tool=tool, engine="Clean Gold EMA", strategy="unverified",
                observed_at=time.time(), status="unavailable", runtime_fresh=False,
                broker_available=False, control_backend_verified=False, control_requests_enabled=False,
                operation_authorized=False, execution_readiness="unconfirmed",
                reported_blocker=None, reconciliation_summary_fresh=False, historical_ownership_verified=False,
                recovery_verified=False, deployment_authorized=False,
                limitation="Read-only observations. No execution, recovery or protection attestation.")
    try:
        before = service()
        running = before["ActiveState"] == "active" and before["SubState"] == "running"
        base.update(service_running=running, service_restarts=int(before["NRestarts"]))
        require(running and int(before["MainPID"]) > 0 and before["WorkingDirectory"] == str(CURRENT))
        base["reported_blocker"] = "runtime_inventory_unverified"
        profile = active_profile()
        require(profile is not None and inventory_matches(profile))
        base["strategy"] = profile.strategy
        base["reported_blocker"] = "snapshot_or_entry_unverified"
        import pwd
        uid = pwd.getpwnam("recovertrading").pw_uid
        data = json.loads(trusted(REPORTS / "current.json", uid, 262144))
        gate = json.loads(trusted(ENTRY, 0, 4096))
        fields = validate(data, gate, time.time(), profile, REVIEW_PROFILE, int(before["MainPID"]))
        fields["detail"] = None
        try:
            extra = json.loads(trusted(REPORTS / "admin-detail.json", uid, 65536))
            fields["detail"] = detail(extra, int(before["MainPID"]), fields, time.time(), profile)
        except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, RuntimeError):
            pass
        require(service() == before and CURRENT.resolve(strict=True) == release_path(profile))
        base.update(fields, status="observed", pid=int(before["MainPID"]),
                    release=dict(commit=profile.commit, manifest_sha256=profile.manifest,
                                 manifest_kind=profile.manifest_kind,
                                 inventory_sha256=profile.tree, inventory_verified=True,
                                 runtime_commit_verified=False))
        if tool == "gold_broker_evidence" and not base["broker_available"]:
            base["status"] = "broker_unavailable"
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, OverflowError, subprocess.SubprocessError):
        pass
    return base
