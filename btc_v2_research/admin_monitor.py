"""Read-only Admin extension for BTC V3; no broker or execution imports.

Register on the Admin server only through a separately approved signed Admin
release. Installing BTC code must never modify a running signed Admin payload.
"""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

SERVICE="recover-btc-v3-demo.service"
EXPORT=Path("/var/lib/recover-btc-v3-monitor/report.json")
SAFE_KEYS=frozenset(("event","status","action","stage","reason","error_type","execution_effect",
    "execution_eligible","conditions","failed_conditions","strategy","regime","feature_details",
    "decision","recovery_status","price_condition_checks","position_count","order_count",
    "unknown_order_count","duplicate","partial_fill","filled_contracts","trend","volatility",
    "structure","flow","depth","open_interest","liquidations","macro","positioning",
    "weight","long_points","short_points","identity","fixed_leverage","capital","recovery",
    "coverage","score","score_margin","market_freshness","confirmation","cooldown","cooldown_remaining","immediate_confirmation","raw_bullish","raw_bearish","selected_quantity","ema9_15m","ema21_15m","prior_high","prior_low",
    "sweep_up","sweep_down","mode","symbol","required_leverage","allocation_per_entry",
    "account_identity_verified","parent_membership_verified","gold_main_isolation_verified",
    "market_status","weighted_coverage","bullish_score","bearish_score","observation_time",
    "unavailable_features","product_verified","leverage_verified","wallet_read_succeeded",
    "single_wallet_account","open_order_count","protection_status","protection_structure_verified",
    "orders_adopted","identity_evidence_source","account_snapshot_status","blockers","updated_at",
    "market_error_type","account_error_type","identity_evidence_error_type","engine_error_type",
    "entry_sizing_verified","settlement_verified","available_margin_verified","engine_status",
    "intelligence_error_type","stream_session_age","observed_feature_sources","exchange_completeness_verified",
    "intelligence_diagnostics","provider","stream_active","feature_diagnostics","book","oi","funding",
    "broker_read_endpoint","broker_read_http_status","broker_read_network_error",
    "broker_read_recovery_state","broker_read_failure_count","broker_read_retry_due",
    "broker_read_retry_delay_seconds","broker_read_recovery_advisory_only"))


def sanitized(value,depth=0):
    if depth>8:raise ValueError("export_too_deep")
    if isinstance(value,dict):
        return {k:sanitized(v,depth+1) for k,v in value.items() if k in SAFE_KEYS}
    if isinstance(value,list):return [sanitized(v,depth+1) for v in value[:240]]
    if value is None or type(value) in (bool,int,float):return value
    if type(value) is str and len(value)<=160 and re.fullmatch(r"[A-Za-z0-9_ .:/+\-]*",value):return value
    raise ValueError("invalid_export_value")


def read_export(path=EXPORT,*,clock=time.time):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or info.st_size>262144:
            raise ValueError("untrusted_export")
        doc=json.loads(stream.read(262145))
    if doc.get("service")!=SERVICE or not 0<=clock()-doc["updated_at"]<=180:
        raise ValueError("stale_or_wrong_service_export")
    return dict(service=SERVICE,updated_at=doc["updated_at"],health=sanitized(doc["health"]),
                events=sanitized(doc.get("events",[])[:40]),execution_effect="none")


def btc_v3_health():
    result=subprocess.run(["/usr/bin/systemctl","show",SERVICE,
        "--property=ActiveState,SubState,MainPID,ExecMainStatus,NRestarts"],
        capture_output=True,text=True,timeout=10,env={"PATH":"/usr/bin:/bin","LANG":"C"})
    fields={k:v for line in result.stdout.splitlines() if "=" in line for k,v in [line.split("=",1)]
            if k in ("ActiveState","SubState","MainPID","ExecMainStatus","NRestarts")}
    return dict(service=SERVICE,exit_code=result.returncode,fields=fields,execution_effect="none")


def btc_v3_qa_report():
    try:return read_export()
    except (OSError,ValueError,KeyError,TypeError):
        return dict(status="export_unavailable_invalid_or_stale",execution_effect="none")


def btc_v3_logs(minutes:int=60):
    if type(minutes) is not int or not 1<=minutes<=1440:raise ValueError("invalid_window")
    result=subprocess.run(["/usr/bin/journalctl","-u",SERVICE,"--since",f"-{minutes} minutes",
        "--no-pager","-n","500","-o","cat"],capture_output=True,text=True,timeout=10,
        env={"PATH":"/usr/bin:/bin","LANG":"C"})
    lines=result.stdout.splitlines()
    denied=any(x in result.stderr.lower() for x in ("permission denied","not seeing messages","insufficient permissions"))
    return dict(service=SERVICE,readable=result.returncode==0 and not denied,
        permission_denied=denied,lines_scanned=min(len(lines),500),
        failure_events=sum('"failure"' in line or '"error_type"' in line or
                           '"account_error_type"' in line or '"engine_error_type"' in line for line in lines),
        execution_effect="none")


def register(server):
    for tool in (btc_v3_health,btc_v3_logs,btc_v3_qa_report):server.tool()(tool)
