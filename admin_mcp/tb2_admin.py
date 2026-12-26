"""Separate TB2 admin MCP. No broker imports or order methods.
Read operations inspect the host or a separate public-source checkout.
Write operations use explicitly injected approval handlers, or the legacy local queue.
No arbitrary shell, secret-file reader, root endpoint or live checkout writes.
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
import uuid
from pathlib import Path
from btc_v3_monitor import btc_v3_health,btc_v3_logs,btc_v3_qa_report

VERSION = "tb2-admin-v2-dev"
SOURCE = Path(os.environ.get("TB2_ADMIN_SOURCE", "/opt/tb2-admin-source")).resolve()
QUEUE = Path(os.environ.get("TB2_ADMIN_QUEUE", "/var/lib/tb2-admin/requests")).resolve()
SNAPSHOTS = Path(os.environ.get("TB2_ADMIN_SNAPSHOTS", "/var/lib/recover-mcp-snapshots")).resolve()
SERVICES = tuple(x for x in os.environ.get("TB2_ADMIN_SERVICES", "").split(",") if re.fullmatch(r"[a-zA-Z0-9_.@-]+\.service", x))
DB_NAMES = {"market.sqlite", "orders.sqlite", "decisions.sqlite", "signal_research.sqlite"}
SOURCE_SUFFIXES = {".py", ".md", ".toml", ".js", ".ts", ".tsx", ".css", ".html"}
DENY = re.compile(r"secret|credential|token|password|private|\.env|\.pem|\.key", re.I)
IDENT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}")
GIT = "/usr/bin/git"

def command(args, cwd=None, seconds=15):
    # All callers use fixed argv and bounded input. Never invoke a shell.
    if args and args[0] == GIT:
        args = [GIT, "-c", "safe.directory="+str(SOURCE), *args[1:]]
    p = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=seconds,
                       env={"PATH":"/usr/bin:/bin","LANG":"C","GIT_CONFIG_NOSYSTEM":"1",
                            "GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0",
                            "GIT_OPTIONAL_LOCKS":"0","GIT_PAGER":"cat"})
    return {"exit_code":p.returncode,"stdout":p.stdout[:24000],
            "stderr":p.stderr[:2000]}

def service(name):
    if name not in SERVICES:
        raise ValueError("service not configured by VM administrator")
    return name

def ref(value):
    if not re.fullmatch(r"[0-9a-f]{40}",value):
        raise ValueError("use exact 40-character commit SHA")
    return value

def identifier(value):
    if not IDENT.fullmatch(value):
        raise ValueError("invalid identifier")
    return value

def source_path(value):
    p=Path(value)
    if p.is_absolute() or ".." in p.parts or not p.parts or any(x.startswith(".") for x in p.parts):
        raise ValueError("invalid source path")
    if DENY.search(value) or p.suffix not in SOURCE_SUFFIXES:
        raise ValueError("only non-sensitive source extensions")
    return p.as_posix()

def database(relative):
    p=Path(relative)
    if p.is_absolute() or ".." in p.parts or p.name not in DB_NAMES:
        raise ValueError("only configured snapshot database names")
    q=SNAPSHOTS/p
    if q.resolve()!=q or not q.is_file():
        raise ValueError("snapshot unavailable or symlink")
    return q

def stage(action, args):
    # Queue must be provisioned by the VM operator and kept private.
    if not QUEUE.is_dir() or QUEUE.stat().st_mode & 0o077:
        raise RuntimeError("private approval queue not configured")
    request_id=uuid.uuid4().hex
    record={"id":request_id,"version":VERSION,"created":int(time.time()),
            "action":action,"arguments":args,"status":"pending_local_approval"}
    path=QUEUE/(request_id+".json")
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"w") as f:
        json.dump(record,f,sort_keys=True);f.flush();os.fsync(f.fileno())
    return {"request_id":request_id,"status":"pending_local_approval",
            "action":action,"execution_effect":"none"}

def server_health():
    """Read disk, memory, load and uptime. No secrets or process arguments."""
    d=shutil.disk_usage("/")
    memory={}
    for row in Path("/proc/meminfo").read_text().splitlines():
        k,_,v=row.partition(":")
        if k in {"MemTotal","MemAvailable","SwapTotal","SwapFree"}:memory[k]=v.strip()
    return {"version":VERSION,"disk_total":d.total,"disk_free":d.free,
            "load_average":os.getloadavg(),"memory":memory,
            "uptime_seconds":float(Path("/proc/uptime").read_text().split()[0]),
            "execution_effect":"none"}

def disk_usage():
    """Report filesystem usage and bounded top-level directory sizes."""
    return {"filesystems":command(["/usr/bin/df","-h","-x","tmpfs","-x","devtmpfs"]),
            "directories":command(["/usr/bin/du","-x","-d1","/opt","/var/log"],seconds=30),
            "note":"directory totals reflect MCP account permissions"}

def disk_cleanup(profile: str="package_cache_and_old_journal"):
    """Request approved cache and archived journal cleanup. Never delete project data."""
    if profile!="package_cache_and_old_journal":raise ValueError("unsupported cleanup profile")
    return stage("disk_cleanup",{"profile":profile})

def list_files():
    """List tracked non-sensitive source paths from the separate checkout."""
    r=command([GIT,"ls-files"],SOURCE)
    if r["exit_code"]:return {"status":"source_unavailable"}
    paths=[]
    for line in r["stdout"].splitlines():
        try:paths.append(source_path(line))
        except ValueError:pass
    return {"paths":paths,"note":"bounded tracked-source listing; no VM configuration"}

def read_file(path: str):
    """Read a tracked non-sensitive file from committed source, not the live VM tree."""
    p=source_path(path)
    r=command([GIT,"show","HEAD:"+p],SOURCE)
    if r["exit_code"]:return {"status":"unavailable"}
    if re.search(r"(?i)(api[_-]?key|password|secret|access[_-]?token)\s*[:=]\s*['\"][^'\"]{8,}",r["stdout"]):
        return {"status":"potential_secret_detected"}
    return {"path":p,"content":r["stdout"],"note":"bounded committed-source excerpt"}

def apply_patch(patch: str):
    """Stage a bounded source patch for human review in a separate checkout."""
    if not patch.startswith("diff --git ") or len(patch)>60000 or "\x00" in patch:
        raise ValueError("expected unified git diff, up to 60KB")
    return stage("apply_patch",{"patch":patch})

def service_status():
    """Discover Recover Trading units without expanding mutation permissions."""
    discovered=service_inventory()
    names=sorted(set(SERVICES)|{row['unit'] for row in discovered.get('services',[])})
    return {s:command(["/usr/bin/systemctl","show",s,"--property=LoadState,ActiveState,SubState,MainPID,ExecMainStatus,NRestarts"]) for s in names}


def service_inventory():
    """Discover bounded Recover Trading service identities, never process arguments."""
    from service_inventory import inventory
    try:return dict(inventory(),execution_effect='none')
    except (OSError,ValueError,subprocess.SubprocessError):
        return dict(status='inventory_unavailable',services=[],execution_effect='none')


def read_service(name):
    if name in SERVICES:return name
    if name in {row['unit'] for row in service_inventory().get('services',[])}:return name
    raise ValueError('Recover Trading service not discovered')


def source_revision():
    """Independently verify the configured standalone source checkout."""
    gitdir=SOURCE/'.git'
    if not gitdir.is_dir() or gitdir.is_symlink():
        return dict(status='standalone_source_unavailable',execution_effect='none')
    top=command([GIT,'rev-parse','--show-toplevel'],SOURCE)
    head=command([GIT,'rev-parse','--verify','HEAD^{commit}'],SOURCE)
    if (top['exit_code'] or head['exit_code'] or Path(top['stdout'].strip())!=SOURCE
            or not re.fullmatch('[0-9a-f]{40}',head['stdout'].strip())):
        return dict(status='source_verification_failed',execution_effect='none')
    return dict(status='verified',commit=head['stdout'].strip(),checkout=str(SOURCE),
                execution_effect='none')

def service_logs(name: str, minutes: int=60):
    """Read aggregate service error counts, not raw log content or secrets."""
    read_service(name)
    if not 1<=minutes<=1440:raise ValueError("minutes must be 1..1440")
    r=command(["/usr/bin/journalctl","--no-pager","-u",name,"--since",f"{minutes} minutes ago","-n","3000","-o","cat"])
    lines=r["stdout"].splitlines()
    return {"service":name,"observed_lines":len(lines),"exit_code":r["exit_code"],
            "counts":{k:sum(k in s.lower() for s in lines) for k in ("error","exception","timeout","http_402","failed","disk full")},
            "note":"bounded aggregate only; verify journal permission locally"}

def restart_service(name: str):
    """Request restart of an allowlisted service after local approval."""
    return stage("restart_service",{"service":service(name)})


def start_service(name: str):
    """Request starting one discovered, root-provisioned service with an exact approval."""
    return stage('host_service',dict(service=read_service(name),action='start'))


def stop_service(name: str):
    """Request stopping one discovered service; no action occurs without approval."""
    return stage('host_service',dict(service=read_service(name),action='stop'))


def configure_engine(resource: str, patch_json: str):
    """Request a root-provisioned non-secret JSON change; reload/restart is separate."""
    from host_operation_spec import validate
    arguments=validate('host_configure',dict(resource=resource,patch_json=patch_json))
    return stage('host_configure',arguments)


def backup_host_database(resource: str):
    """Request a consistent backup of an exact administrator-provisioned SQLite resource."""
    from host_operation_spec import validate
    return stage('host_database_backup',validate('host_database_backup',dict(resource=resource)))


def cleanup_host_cache(profile: str):
    """Request bounded retention cleanup of a root-provisioned flat cache."""
    from host_operation_spec import validate
    return stage('host_cleanup',validate('host_cleanup',dict(profile=profile)))

def git_status():
    """Read separate source checkout status."""
    return command([GIT,"status","--short","--branch","--untracked-files=no"],SOURCE)


def source_branches():
    """List local source branch names and exact revisions, with no commit messages."""
    return command([GIT,'for-each-ref','--count=100','--format=%(objectname) %(refname:short)','refs/heads/','refs/remotes/'],SOURCE)


def switch_source_branch(branch:str,commit_sha:str):
    """Request switching the isolated checkout to a branch at its exact verified remote head."""
    from admin_operation_spec import validate
    return stage('switch_source_branch',validate('switch_source_branch',dict(branch=branch,commit_sha=commit_sha)))


def run_test_profile(profile:str):
    """Request the standard, BTC V3 or Admin regression suite in the isolated worker."""
    from admin_operation_spec import validate
    return stage('run_test_profile',validate('run_test_profile',dict(profile=profile)))

def git_diff():
    """Read changed-file names and line counts; no secret-bearing raw working diff."""
    return command([GIT,"diff","--stat","--no-ext-diff","--no-textconv","HEAD"],SOURCE)

def git_commit(message: str):
    """Request committing reviewed changes in the separate source checkout."""
    if not 1<=len(message)<=200 or any(ord(c)<32 for c in message):raise ValueError("invalid message")
    return stage("git_commit",{"message":message})

def run_tests():
    """Request tests in an isolated test environment with no broker credentials."""
    return stage("run_tests",{"profile":"unittest"})

def deploy_version(commit_sha: str):
    """Request deployment of an exact tested commit, subject to local review."""
    receipt = stage("deploy_version", {"commit_sha": ref(commit_sha)})
    receipt["approval_url"] = "https://tradingbot.micirql.com/admin/approvals?request=" + receipt["request_id"]
    return receipt

def install_dependency(package: str, version: str):
    """Request a pinned dependency; never install directly from tool input."""
    identifier(package);identifier(version)
    return stage("install_dependency",{"package":package,"version":version})

def database_inspect(relative: str):
    """Read table names from a configured snapshot only; never query live DBs."""
    q=database(relative)
    from contextlib import closing
    with closing(sqlite3.connect(q.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        rows=db.execute("SELECT name,type FROM sqlite_master WHERE type IN ('table','view') ORDER BY name LIMIT 100").fetchall()
    return {"snapshot":relative,"objects":rows,"bytes":q.stat().st_size}

def database_backup(relative: str):
    """Request a consistent SQLite backup of an allowlisted snapshot."""
    database(relative)
    return stage("database_backup",{"relative":relative})

def create_snapshot(label: str):
    """Request a VM-operator-reviewed recovery snapshot."""
    return stage("create_snapshot",{"label":identifier(label)})

def rollback_version(commit_sha: str):
    """Request rollback to an exact previously verified revision."""
    return stage("rollback_version",{"commit_sha":ref(commit_sha)})

def audit_history():
    """Read bounded request metadata only. Arguments and sensitive data are omitted."""
    if not QUEUE.is_dir():return {"status":"queue_unavailable"}
    out=[]
    for p in sorted(QUEUE.glob("*.json"),key=lambda x:x.name)[:2000]:
        try:
            if p.is_symlink() or p.stat().st_size>100000:continue
            r=json.loads(p.read_text())
            out.append({k:r.get(k) for k in ("id","created","action","status")})
        except (OSError,ValueError):continue
    return {"requests":sorted(out,key=lambda x:x.get("created") or 0,reverse=True)[:50],
            "note":"local request journal, not proof of completed operations"}


def admin_capabilities():
    """Report registered tools and actual approval model without exposing secrets."""
    return {"version": VERSION, "tools": [t.__name__ for t in TOOLS],
            "tool_count": len(TOOLS), "approval_mode": "pending_local_approval",
            "remote_execution": False, "execution_effect": "none"}

def service_diagnostics(name: str, minutes: int=60):
    """Distinguish unavailable journal access from an empty or readable journal."""
    read_service(name)
    if not 1 <= minutes <= 1440:
        raise ValueError("minutes must be 1..1440")
    r = command(["/usr/bin/journalctl", "--no-pager", "-u", name,
                 "--since", f"{minutes} minutes ago", "-n", "1000", "-o", "cat"])
    denied = any(x in r["stderr"].lower() for x in ("permission", "access denied", "not seeing messages"))
    lines = r["stdout"].splitlines()
    state = "permission_limited" if denied else ("unavailable" if r["exit_code"] else ("readable" if lines else "empty_or_not_visible"))
    return {"service": name, "minutes": minutes, "journal_status": state,
            "exit_code": r["exit_code"], "observed_lines": len(lines),
            "counts": {k: sum(k in line.lower() for line in lines) for k in ("error","exception","timeout","failed")} if state == "readable" else None,
            "execution_effect": "none"}


def gold_v2_qa_report(limit: int=40):
    """Read a dedicated sanitized Gold V2 QA export, never raw trading databases."""
    if not 1 <= limit <= 240:
        raise ValueError("limit must be 1..240")
    path = Path("/var/lib/tb2-admin/gold-v2-qa.json")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            import stat
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return {"status":"invalid_export"}
            raw = f.read(1048577)
        if len(raw) > 1048576:
            return {"status":"export_too_large"}
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("scans"), list):
            return {"status":"invalid_export"}
        scans = []
        for row in data["scans"]:
            if not isinstance(row, dict):
                continue
            ts = row.get("timestamp")
            if type(ts) not in (int,float) or not 0 < ts <= time.time()+5:
                continue
            conditions = row.get("conditions", {})
            if not isinstance(conditions, dict):
                continue
            clean = {k:v for k,v in conditions.items() if re.fullmatch(r"[a-zA-Z0-9_]{1,64}",k) and type(v) is bool}
            scans.append({"timestamp":ts,"conditions":clean})
        scans.sort(key=lambda x:x["timestamp"])
        age = round(time.time()-scans[-1]["timestamp"],1) if scans else None
        gaps = [b["timestamp"]-a["timestamp"] for a,b in zip(scans,scans[1:])]
        return {"status":"fresh" if age is not None and age <= 45 else ("stale" if scans else "no_valid_scans"),
                "expected_interval_seconds":15,"latest_scan_age_seconds":age,
                "observed_scan_count":len(scans),"largest_observed_gap_seconds":max(gaps) if gaps else None,
                "scans":scans[-limit:],"execution_effect":"none"}
    except FileNotFoundError:
        return {"status":"export_not_configured","execution_effect":"none"}
    except (OSError,ValueError):
        return {"status":"export_unavailable_or_invalid","execution_effect":"none"}


def gold_v2_entry_journal(limit: int=10):
    """Read a provisioned QA snapshot; never create or mutate a database."""
    if not 1 <= limit <= 40:
        raise ValueError("limit must be 1..40")
    path = SNAPSHOTS / "gold-v2" / "entry_qa.sqlite"
    try:
        if path.resolve() != path or not path.is_file():
            return {"status":"snapshot_unavailable"}
    except OSError:
        return {"status":"snapshot_permission_limited","execution_effect":"none"}
    from contextlib import closing
    try:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
            db.execute("PRAGMA query_only=ON")
            rows = db.execute("SELECT boundary,started,finished,CASE WHEN length(detail)<=262144 THEN detail END FROM scans ORDER BY boundary DESC,started DESC LIMIT ?",(limit,)).fetchall()
        out = []
        for boundary,started,finished,detail in rows:
            event = json.loads(detail) if detail else {}
            scan = event.get("scan") or {}
            setups = {}
            for direction in ("LONG","SHORT"):
                setups[direction] = {}
                for family, conditions in scan.get("setups",{}).get(direction,{}).items():
                    if not re.fullmatch(r"mark_[a-z_]{1,50}",family):
                        continue
                    setups[direction][family] = {}
                    for name,c in conditions.items():
                        if not re.fullmatch(r"[a-z_0-9]{1,64}",name):
                            continue
                        setups[direction][family][name] = {k:c.get(k) for k in ("value","operator","threshold","passed") if c.get(k) is None or type(c.get(k)) in (int,float,bool) or c.get(k) in ("==",">",">=","<","<=","higher_highs_lows","lower_highs_lows")}
            out.append({"boundary":boundary,"started":started,"finished":finished,
                        "observed":scan.get("data_status")=="observed",
                        "matches_engine":scan.get("matches_engine") if type(scan.get("matches_engine")) is bool else None,
                        "setups":setups})
        return {"status":"observed" if out else "empty","records":out,
                "latest_record_age_seconds":round(time.time()-out[0]["finished"],1) if out else None,
                "note":"entry boundary records, not proof of 15-second scan cadence"}
    except (sqlite3.Error,ValueError,TypeError,AttributeError):
        return {"status":"snapshot_invalid_or_unreadable"}

def _gold_diagnostic_export(tool):
    """Invoke a fixed read-only utility as the existing unprivileged connector user."""
    if tool not in ("gold_execution_health", "gold_reconciliation_evidence"):
        raise ValueError("unsupported diagnostic")
    unavailable = {"tool": tool, "symbol": "XAUTUSD", "status": "diagnostics_unavailable",
                   "execution_effect": "none"}
    try:
        result = subprocess.run(
            ["/usr/bin/python3", "-I", "-B",
             "/opt/tb2-gold-diagnostics-v1/gold_diagnostics.py", tool],
            cwd="/", env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
            capture_output=True, timeout=8, check=True)
        if len(result.stdout) > 8192:
            return unavailable
        data = json.loads(result.stdout)
        if (not isinstance(data, dict) or data.get("tool") != tool
                or data.get("symbol") != "XAUTUSD" or data.get("execution_effect") != "none"):
            return unavailable
        if tool == "gold_execution_health":
            keys = ("tool", "symbol", "observed_at", "service_running", "service_restarts",
                    "runtime_fresh", "runtime_age_seconds", "controller_status", "execution_readiness",
                    "qa_fresh", "qa_age_seconds", "qa_scan_count", "execution_effect", "limitation")
            if data.get("execution_readiness") not in ("blocked", "disabled", "unconfirmed"):
                return unavailable
        else:
            keys = ("tool", "symbol", "observed_at", "runtime_fresh", "reported_controller_status",
                    "reported_blocker", "authoritative_closure_evidence", "historical_ownership_verified",
                    "recovery_verified", "execution_effect", "limitation")
            if (data.get("historical_ownership_verified") is not False
                    or data.get("recovery_verified") is not False):
                return unavailable
        if not all(k in data and type(data[k]) in (str, int, float, bool, type(None)) for k in keys):
            return unavailable
        return {k: data[k] for k in keys}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return unavailable


def gold_execution_health():
    """Read Gold service and sanitized runtime diagnostics; never authorizes execution."""
    return _gold_diagnostic_export("gold_execution_health")


def gold_reconciliation_evidence():
    """Read a limited reconciliation summary, not authoritative closure evidence."""
    return _gold_diagnostic_export("gold_reconciliation_evidence")



# Admin V3: fixed-target, read-only operational discovery. No broker or control mutations.
_GOLD_RELEASE_UNITS = (
    'recover-gold-clean-ema.service',
    "recover-gold-v2-mark-demo.service",
    "recover-gold-v2-mark-hybrid.service",
    "recover-gold-six-shadow.service",
)

def active_release_inventory():
    """Observe configured Gold service release directories and process state; never infer a loaded commit."""
    import hashlib
    import stat
    rows = []
    for unit in (*_GOLD_RELEASE_UNITS,
                 "recover-gold-clean-ema.service"):
        row = {"unit": unit, "status": "unavailable", "runtime_commit_verified": False}
        try:
            result = command(["/usr/bin/systemctl", "show", unit,
                "--property=LoadState,ActiveState,SubState,MainPID,NRestarts,WorkingDirectory"])
            if result["exit_code"] != 0:
                rows.append(row)
                continue
            props = dict(line.split("=", 1) for line in result["stdout"].splitlines() if "=" in line)
            for key in ("LoadState", "ActiveState", "SubState"):
                value = props.get(key, "")
                row[key] = value if re.fullmatch(r"[a-z-]{1,32}", value) else None
            for key in ("MainPID", "NRestarts"):
                value = props.get(key, "")
                row[key] = int(value) if re.fullmatch(r"[0-9]{1,12}", value) else None
            raw = props.get("WorkingDirectory", "")
            row["status"] = "observed"
            row["release_directory"] = None
            row["manifest_sha256"] = None
            if unit == "recover-gold-clean-ema.service":
                row["engine"] = "Clean Gold EMA"
                row["strategy"] = "ema_multiframe"
                row["environment"] = "delta_india_demo"
                if raw == "/opt/recover-gold/clean-current":
                    resolved = Path(raw).resolve()
                    if re.fullmatch(
                        r"/opt/recover-gold/clean-releases/[0-9a-f]{40}-standalone",
                        str(resolved)
                    ):
                        row["release_directory"] = str(resolved)
                        row["release_label"] = resolved.name
                        row["configured_commit"] = resolved.name.split("-")[0]
            # Only known release trees; do not follow user-supplied paths or expose arbitrary properties.
            if re.fullmatch(r"/opt/recover-gold/(?:components/(?:hybrid|shadow)/)?releases/[A-Za-z0-9_.-]{1,128}", raw):
                root = Path(raw)
                if root.name not in (".", "..") and root.resolve() == root:
                    row["release_directory"] = raw
                    row["release_label"] = root.name
                    try:
                        fd = os.open(root / "manifest.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                        with os.fdopen(fd, "rb") as stream:
                            if stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                                data = stream.read(1048577)
                                if len(data) <= 1048576:
                                    row["manifest_sha256"] = hashlib.sha256(data).hexdigest()
                    except OSError:
                        pass
        except (OSError, ValueError, subprocess.SubprocessError, RuntimeError):
            row["status"] = "unavailable"
        rows.append(row)
    try:
        source = source_revision()
    except (OSError, ValueError, subprocess.SubprocessError, RuntimeError):
        source = {"status": "source_verification_failed"}
    return {"symbol": "XAUTUSD", "observed_at": int(time.time()),
            "source_checkout": source, "services": rows, "execution_effect": "none",
            "limitation": "Configured working directory and on-disk manifest digest are observations, not signed runtime identity or loaded-code verification."}


def _project_blocker_report(operation_manager=None, release_manager=None):
    """Collect explicit operational prerequisites; unknown observations never authorize a release."""
    blockers = []
    def add(code, state, detail):
        blockers.append({"code": code, "state": state, "detail": detail})
    try:
        source = source_revision()
        if source.get("status") != "verified":
            add("source_checkout", "unknown", "Standalone source revision not verified.")
        else:
            paths = ("admin_mcp/test_admin.py", "admin_mcp/test_admin_operation_worker.py",
                     "admin_mcp/test_admin_operations.py", "admin_mcp/test_admin_v2.py")
            result = command([GIT, "ls-tree", "-r", "--name-only", "HEAD", "--", *paths], SOURCE)
            if result["exit_code"] != 0:
                add("admin_test_source", "unknown", "Cannot inspect Admin regression paths.")
            elif not set(paths).issubset(set(result["stdout"].splitlines())):
                add("admin_test_source", "missing", "Standalone source lacks required Admin regression modules.")
    except (OSError, ValueError, subprocess.SubprocessError, RuntimeError):
        add("source_checkout", "unknown", "Source inspection unavailable.")
    resources = None
    if operation_manager is not None:
        try:
            candidate = operation_manager.inspect("capabilities", {})
            if isinstance(candidate, dict):
                resources = candidate
        except Exception:
            pass  # No raw error strings, secrets or permission assumptions.
    if resources is None:
        add("host_resources", "unknown", "Dedicated host resource inventory unavailable.")
    else:
        for key, code in (("databases", "database_resources"), ("configurations", "configuration_resources"),
                          ("cleanup_profiles", "cleanup_resources")):
            value = resources.get(key)
            if not isinstance(value, (list, dict)):
                add(code, "unknown", "Resource provisioning could not be established.")
            elif not value:
                add(code, "missing", "No resources registered for this capability.")
        mode = resources.get("approval")
        if mode == "exact_transaction_passkey":
            if resources.get("public_verifier_ready") is not True:
                add("host_passkey_verifier", "missing" if resources.get("public_verifier_ready") is False else "unknown",
                    "Host passkey verification not confirmed ready.")
        elif mode != "authenticated_connector":
            add("host_authorization_mode", "unknown", "Configured host authorization mode not established.")
    if release_manager is None:
        add("release_manager", "missing", "Signed release manager not connected.")
    else:
        # Host passkey readiness is not a release-signature or artifact check.
        # This report has no exact candidate or independent release attestation.
        add("independent_release_verifier", "unknown",
            "Independent verification of an exact candidate and its complete package is not established by host capabilities.")
    try:
        health = gold_execution_health()
        evidence = gold_reconciliation_evidence()
        if health.get("runtime_fresh") is not True:
            add("gold_runtime_evidence", "unknown", "Gold runtime observations stale or unavailable.")
        if evidence.get("historical_ownership_verified") is not True or evidence.get("recovery_verified") is not True:
            add("gold_reconciliation", "unverified", "Diagnostic summary cannot establish historical ownership or recovery.")
    except (OSError, ValueError, subprocess.SubprocessError, RuntimeError):
        add("gold_runtime_evidence", "unknown", "Gold diagnostic observation unavailable.")
    return {"status": "blockers_observed" if blockers else "no_blockers_observed",
            "symbol": "XAUTUSD", "observed_at": int(time.time()), "blockers": blockers,
            "execution_effect": "none",
            "limitation": "Partial read-only readiness inventory; absence of observed blockers is not deployment or trading authorization."}


def project_blocker_report():
    """Report observed project blockers and missing provisioning without modifying state."""
    return _project_blocker_report()


# The preflight and unsigned preview use only committed source in the standalone
# checkout. They cannot sign, activate a release or change a trading service.
_CONNECTOR_PACKAGE_FILES = (
    'ema_runtime.py', 'ema_package.py',
    "vm_connector.py", "tb2_admin.py", "legacy_stdio.py", "admin_operation_spec.py",
    "shell_spec.py", "shell_tools.py", "service_inventory.py", "btc_v3_monitor.py",
    "host_operation_spec.py", "build_vm_connector.py", "build_release_package.py", "consolidated_package.py",
)

def release_preflight(commit_sha: str):
    """Check local immutable candidate inputs. This is not a deployment authorization."""
    commit_sha = ref(commit_sha)
    report = {"commit_sha": commit_sha, "execution_effect": "none",
              "deployment_authorized": False, "signature_verified": False,
              "batch_tests_verified": False, "runtime_compatibility_verified": False,
              "missing_files": [], "status": "source_unavailable"}
    try:
        source = source_revision()
        if source.get("status") != "verified":
            return report
        check = command([GIT, "rev-parse", "--verify", commit_sha + "^{commit}"], SOURCE)
        if check["exit_code"] or check["stdout"].strip() != commit_sha:
            report["status"] = "candidate_commit_unavailable"
            return report
        expected = {"admin_mcp/" + name for name in _CONNECTOR_PACKAGE_FILES}
        listed = command([GIT, "ls-tree", "-r", commit_sha, "--", *sorted(expected)], SOURCE)
        if listed["exit_code"]:
            return report
        regular = set()
        for line in listed["stdout"].splitlines():
            match = re.fullmatch(r"100(?:644|755) blob [0-9a-f]{40}\t([^\t]+)", line)
            if match:
                regular.add(match.group(1))
        report["missing_files"] = sorted(expected - regular)
        report["source_commit"] = source.get("commit")
        report["status"] = "candidate_inputs_observed" if not report["missing_files"] else "candidate_inputs_incomplete"
        return report
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return report


def release_candidate_build(commit_sha: str, sequence: int):
    """Build and verify an unsigned consolidated preview; never install or sign."""
    import tempfile
    import zipfile
    import tarfile
    from consolidated_package import build, verify_contents, verified_bootstrap_payload, _read
    commit_sha = ref(commit_sha)
    if type(sequence) is not int or not 1 <= sequence < 2**63:
        raise ValueError("invalid release sequence")
    preflight = release_preflight(commit_sha)
    result = {"commit_sha": commit_sha, "sequence": sequence,
              "status": "candidate_inputs_unavailable", "execution_effect": "none",
              "signed": False, "deployable": False, "artifact_retained": False,
              "preflight_status": preflight["status"]}
    if preflight["status"] != "candidate_inputs_observed":
        return result
    try:
        with tempfile.TemporaryDirectory(prefix="tb2-admin-candidate-") as directory:
            dest = Path(directory) / "unsigned"
            build(SOURCE, commit_sha, sequence, dest)
            report = verify_contents(dest, commit_sha, sequence)
            payload = verified_bootstrap_payload(_read(dest / "bootstrap.tar.gz"), commit_sha)
            for name, raw in payload.items():
                if name.endswith(".py"):
                    compile(raw, name, "exec")
            result.update(report, status="unsigned_consolidated_preview_verified",
                          syntax_checked=True)
        return result
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError,
            zipfile.BadZipFile, tarfile.TarError, SyntaxError):
        return dict(result, status="candidate_build_failed")



def gold_control_status():
    """Report observed Gold process and reconciliation state; no operational control is implied."""
    try:
        health = gold_execution_health()
        evidence = gold_reconciliation_evidence()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        health, evidence = {}, {}
    fresh = health.get("runtime_fresh") is True
    evidence_fresh = evidence.get("runtime_fresh") is True
    # The current publisher only supplies an unverified summary, never entry-control
    # state, authoritative positions, protective order coverage or control receipts.
    return {
        "symbol": "XAUTUSD", "observed_at": int(time.time()),
        "service_running": health.get("service_running") if type(health.get("service_running")) is bool else None,
        "runtime_fresh": fresh, "reconciliation_summary_fresh": evidence_fresh,
        "reported_controller_status": health.get("controller_status") if fresh else None,
        "reported_blocker": evidence.get("reported_blocker") if evidence_fresh else None,
        "execution_readiness": health.get("execution_readiness") if fresh else "unconfirmed",
        "entry_pause_state": "unverified", "protective_management_state": "unverified",
        "broker_position_state": "unverified", "reconciliation_state": "unverified",
        "control_backend_verified": False, "control_requests_enabled": False,
        "execution_effect": "none",
        "limitation": "Observations only; service health does not prove execution or protective management readiness."
    }


def _gold_control_preflight(action):
    """Expose missing independently verified prerequisites, never authorize operations."""
    if action not in ("resume", "restart"):
        raise ValueError("unsupported preflight")
    status = gold_control_status()
    checks = [
        {"check": "fresh_runtime_observation", "state": "observed" if status["runtime_fresh"] else "unknown"},
        {"check": "fresh_reconciliation_summary", "state": "observed" if status["reconciliation_summary_fresh"] else "unknown"},
        {"check": "authenticated_control_backend", "state": "unverified"},
        {"check": "authoritative_demo_account_and_position_evidence", "state": "unverified"},
        {"check": "historical_episode_reconciliation", "state": "unverified"},
        {"check": "protective_management_continuity", "state": "unverified"},
        {"check": "current_entry_control_state", "state": "unverified"},
    ]
    if action == "restart":
        checks.extend([
            {"check": "verified_runtime_release_and_rollback", "state": "unverified"},
            {"check": "exclusive_controller_ownership_and_inflight_operation_state", "state": "unverified"},
            {"check": "restart_recovery_and_postcondition_evidence", "state": "unverified"},
        ])
    else:
        checks.extend([
            {"check": "supported_recovery_postconditions", "state": "unverified"},
            {"check": "current_entry_policy_and_operating_window", "state": "unverified"},
        ])
    return {"symbol": "XAUTUSD", "action": action, "status": "prerequisites_unverified",
            "checks": checks, "reported_blocker": status["reported_blocker"],
            "operation_authorized": False, "execution_effect": "none",
            "limitation": "Preliminary read-only preflight; no request, state change or release is performed."}


def gold_resume_preflight():
    """Report outstanding prerequisites for a supported Gold resume operation."""
    return _gold_control_preflight("resume")


def gold_restart_preflight():
    """Report outstanding prerequisites for a supported Gold restart operation."""
    return _gold_control_preflight("restart")


# Matches the offline review packet contract from PR #148. The exporter must be
# independently provisioned; packet presence or digests never establish ownership.
_GOLD_REVIEW_ROLES = (
    "entry_receipt", "position_observations", "closing_receipts",
    "complete_fill_history", "terminal_account_snapshot",
    "submission_journal_snapshot", "operator_statement",
)
_GOLD_REVIEW_DIR = Path("/var/lib/tb2-admin")
_GOLD_REVIEW_NAME = "gold-recovery-review.json"


def _gold_review_inventory():
    """Read only a bounded, protected digest inventory, never raw broker records."""
    import stat
    result = {"status": "packet_unavailable", "present_roles": [],
              "missing_roles": list(_GOLD_REVIEW_ROLES), "duplicate_artifacts": None,
              "provenance_verified": False, "attribution_verified": False}
    try:
        if _GOLD_REVIEW_DIR.resolve() != _GOLD_REVIEW_DIR:
            return dict(result, status="packet_invalid")
        dfd = os.open(_GOLD_REVIEW_DIR, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            ds = os.fstat(dfd)
            if ds.st_uid != 0 or ds.st_mode & 0o022:
                return dict(result, status="packet_invalid")
            fd = os.open(_GOLD_REVIEW_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
            with os.fdopen(fd, "rb") as stream:
                fs = os.fstat(stream.fileno())
                if not stat.S_ISREG(fs.st_mode) or fs.st_uid != 0 or fs.st_mode & 0o022 or fs.st_nlink != 1:
                    return dict(result, status="packet_invalid")
                raw = stream.read(16385)
        finally:
            os.close(dfd)
        if len(raw) > 16384:
            return dict(result, status="packet_invalid")
        def unique(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError("duplicate JSON key")
                value[key] = item
            return value
        packet = json.loads(raw, object_pairs_hook=unique)
        fields = {"schema_version", "review_status", "missing_roles", "duplicate_artifacts",
                  "artifact_sha256", "attribution_verified", "execution_effect"}
        if (not isinstance(packet, dict) or set(packet) != fields
                or type(packet["schema_version"]) is not int or packet["schema_version"] != 1
                or packet["attribution_verified"] is not False or packet["execution_effect"] != "none"):
            return dict(result, status="packet_invalid")
        digests = packet["artifact_sha256"]
        if (not isinstance(digests, dict) or not set(digests).issubset(_GOLD_REVIEW_ROLES)
                or not all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in digests.values())):
            return dict(result, status="packet_invalid")
        missing = [role for role in _GOLD_REVIEW_ROLES if role not in digests]
        duplicates = len(set(digests.values())) != len(digests)
        if (packet["missing_roles"] != missing or packet["duplicate_artifacts"] is not duplicates
                or packet["review_status"] != ("incomplete" if missing or duplicates else "unverified")):
            return dict(result, status="packet_invalid")
        return dict(result, status="packet_incomplete" if missing or duplicates else "packet_present_unverified",
                    present_roles=[role for role in _GOLD_REVIEW_ROLES if role in digests],
                    missing_roles=missing, duplicate_artifacts=duplicates)
    except FileNotFoundError:
        return result
    except (OSError, ValueError, TypeError, RuntimeError):
        return dict(result, status="packet_invalid_or_unreadable")


def gold_broker_evidence():
    """Inventory broker evidence roles from the offline review packet, without raw account data."""
    packet = _gold_review_inventory()
    return {"symbol": "XAUTUSD", "observed_at": int(time.time()), **packet,
            "authoritative_broker_evidence_verified": False, "execution_effect": "none",
            "limitation": "Offline inventory only. Direct authenticated broker evidence collection and independent verification are not implemented here."}


def gold_journal_consistency():
    """Report whether the inputs for an independent journal comparison are available."""
    packet = _gold_review_inventory()
    needed = ("entry_receipt", "closing_receipts", "complete_fill_history",
              "position_observations", "terminal_account_snapshot", "submission_journal_snapshot")
    missing = [role for role in needed if role not in packet["present_roles"]]
    return {"symbol": "XAUTUSD", "packet_status": packet["status"],
            "missing_comparison_roles": missing, "duplicate_artifacts": packet["duplicate_artifacts"],
            "journal_consistency": "unverified", "broker_consistency": "unverified",
            "comparison_performed": False, "execution_effect": "none",
            "limitation": "Artifact inventory is not a comparison of authenticated journal and broker records."}


def gold_recovery_preview():
    """Report missing recovery evidence and review prerequisites without changing any state."""
    packet = _gold_review_inventory()
    summary = gold_reconciliation_evidence()
    return {"symbol": "XAUTUSD", "status": "review_prerequisites_unverified",
            "packet_status": packet["status"], "missing_roles": packet["missing_roles"],
            "duplicate_artifacts": packet["duplicate_artifacts"],
            "reported_blocker": summary.get("reported_blocker") if summary.get("runtime_fresh") is True else None,
            "required_checks": ["authenticate_demo_account_and_complete_exchange_records",
                                "verify_entry_and_closing_order_linkage",
                                "resolve_attribution_discrepancy",
                                "verify_terminal_state_and_journal_snapshot",
                                "independently_review_supported_recovery_contract"],
            "recovery_authorized": False, "execution_effect": "none",
            "limitation": "No mutation plan is generated from unverified inputs."}


def gold_recovery_status():
    """Read current reconciliation observations without assuming that recovery succeeded."""
    summary = gold_reconciliation_evidence()
    fresh = summary.get("runtime_fresh") is True
    packet = _gold_review_inventory()
    return {"symbol": "XAUTUSD", "observed_at": int(time.time()),
            "runtime_fresh": fresh, "packet_status": packet["status"],
            "reported_controller_status": summary.get("reported_controller_status") if fresh else None,
            "reported_blocker": summary.get("reported_blocker") if fresh else None,
            "historical_ownership_verified": False, "recovery_verified": False,
            "recovery_receipt_verified": False, "status": "recovery_unverified",
            "execution_effect": "none",
            "limitation": "Current diagnostic summary and packet inventory are not independent recovery receipts."}


# Compare the on-disk execution scoring inputs with the reviewed candidate.
# Never import the live module, read provider credentials or infer a loaded policy
# from a filename, a source blob match or a currently running systemd unit.
_GOLD_MACRO_REVIEW_COMMIT = "3a18c8cac95ea9cedb696831dc000ca0b469882f"
_GOLD_MACRO_SOURCE_FILES = ("gold_v21_scoring.py", "gold_v2_score.py", "macro_feed.py")


def _gold_source_blob(root, filename):
    import hashlib
    import stat
    if filename not in _GOLD_MACRO_SOURCE_FILES:
        raise ValueError("unsupported source")
    directory = root / "recover_trading"
    if directory.resolve() != directory:
        return None
    dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        ds = os.fstat(dfd)
        if ds.st_uid != 0 or ds.st_mode & 0o022:
            return None
        fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
        with os.fdopen(fd, "rb") as stream:
            fs = os.fstat(stream.fileno())
            if not stat.S_ISREG(fs.st_mode) or fs.st_uid != 0 or fs.st_mode & 0o022:
                return None
            raw = stream.read(262145)
        if len(raw) > 262144:
            return None
        return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()
    finally:
        os.close(dfd)


def gold_macro_status(candidate_commit: str = _GOLD_MACRO_REVIEW_COMMIT):
    """Compare bounded macro source identities and distinguish on-disk code from live provider evidence."""
    candidate_commit = ref(candidate_commit)
    report = {"symbol": "XAUTUSD", "candidate_commit": candidate_commit,
              "observed_at": int(time.time()), "status": "source_comparison_unavailable",
              "release_directory": None, "files": [], "active_macro_policy_verified": False,
              "provider_health": "unverified", "provider_data_freshness": "unverified",
              "runtime_macro_observation": "unverified", "execution_effect": "none",
              "limitation": "On-disk Git blob comparison only; provider/runtime export and loaded-policy verification remain separate."}
    try:
        inventory = active_release_inventory()
        row = next((r for r in inventory["services"] if r["unit"] == 'recover-gold-v2-mark-demo.service'), {})
        raw = row.get("release_directory")
        if not isinstance(raw, str) or not re.fullmatch(r"/opt/recover-gold/releases/[A-Za-z0-9_.-]{1,128}", raw):
            return report
        root = Path(raw)
        if root.name in (".", "..") or root.resolve() != root:
            return report
        report["release_directory"] = raw
        paths = ["recover_trading/" + name for name in _GOLD_MACRO_SOURCE_FILES]
        result = command([GIT, "ls-tree", "-r", candidate_commit, "--", *paths], SOURCE)
        expected = {}
        if result["exit_code"] == 0:
            for line in result["stdout"].splitlines():
                m = re.fullmatch(r"100(?:644|755) blob ([0-9a-f]{40})\t([^\t]+)", line)
                if m and m.group(2) in paths:
                    expected[m.group(2)] = m.group(1)
        for name in _GOLD_MACRO_SOURCE_FILES:
            try:
                observed = _gold_source_blob(root, name)
            except (OSError, RuntimeError, ValueError):
                observed = None
            candidate = expected.get("recover_trading/" + name)
            report["files"].append({"file": name, "on_disk_git_blob": observed,
                                    "candidate_git_blob": candidate,
                                    "comparison": ("match" if observed == candidate else "different")
                                    if observed and candidate else "unavailable"})
        report["status"] = "source_comparison_observed" if all(
            r["comparison"] != "unavailable" for r in report["files"]) else "source_comparison_partial"
        return report
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return report

def gold_release_register(commit_sha: str, manifest_sha256: str):
    """Request approval-bound registration of an exact provisioned Gold review package, never activate it."""
    raise RuntimeError('Gold registry requires authenticated host operation manager')


def gold_release_verify(commit_sha: str, manifest_sha256: str):
    """Verify protected Gold review package and signature; never authorize deployment."""
    raise RuntimeError('Gold registry requires authenticated host operation manager')


def gold_entry_pause(commit_sha: str, manifest_sha256: str, state_digest: str):
    """Request a verified pause of new Gold demo entries; protective management must remain available."""
    raise RuntimeError('Gold operation requires authenticated host and runtime backend')


def gold_checkpoint(commit_sha: str, manifest_sha256: str, state_digest: str):
    """Request a coordinated Gold checkpoint with verified exclusive control."""
    raise RuntimeError('Gold operation requires authenticated host and runtime backend')


def gold_release_deploy(commit_sha: str, manifest_sha256: str, state_digest: str):
    """Request a verified Gold demo release switch, never an Admin connector release."""
    raise RuntimeError('Gold operation requires authenticated host and runtime backend')


def gold_release_rollback(commit_sha: str, manifest_sha256: str, state_digest: str):
    """Request verified code-only Gold rollback; never restore stale trading records."""
    raise RuntimeError('Gold operation requires authenticated host and runtime backend')


def gold_resume(commit_sha: str, manifest_sha256: str, state_digest: str):
    """Request verified Gold demo entry resume under the existing operating policy."""
    raise RuntimeError('Gold operation requires authenticated host and runtime backend')

def gold_reconcile(commit_sha: str, manifest_sha256: str):
    """Observe authoritative Gold historical reconciliation and journal consistency without mutation."""
    raise RuntimeError('Gold observation requires authenticated host and runtime backend')


def gold_postdeploy_verify(commit_sha: str, manifest_sha256: str, action: str = "gold_postdeploy_verify"):
    """Observe Gold runtime postconditions or preview prerequisites for a named Gold operation."""
    raise RuntimeError('Gold observation requires authenticated host and runtime backend')


TOOLS=(gold_release_register,gold_release_verify,gold_entry_pause,gold_checkpoint,gold_release_deploy,gold_release_rollback,gold_resume,gold_reconcile,gold_postdeploy_verify,gold_macro_status,gold_broker_evidence,gold_journal_consistency,gold_recovery_preview,gold_recovery_status,gold_control_status,gold_resume_preflight,gold_restart_preflight,release_preflight,release_candidate_build,active_release_inventory,project_blocker_report,gold_execution_health,gold_reconciliation_evidence,source_branches,switch_source_branch,run_test_profile,start_service,stop_service,configure_engine,backup_host_database,cleanup_host_cache,btc_v3_health,btc_v3_logs,btc_v3_qa_report,service_inventory,source_revision,gold_v2_entry_journal,gold_v2_qa_report,admin_capabilities,service_diagnostics,server_health,disk_usage,disk_cleanup,list_files,read_file,apply_patch,
       service_status,service_logs,restart_service,git_status,git_diff,git_commit,
       run_tests,deploy_version,install_dependency,database_inspect,database_backup,
       create_snapshot,rollback_version,audit_history)



def _bind_gold_report(tool, manager):
    from datetime import datetime, timezone
    from decimal import Decimal
    from hashlib import sha256
    from math import isfinite
    import stat

    COMMIT = "725b57d53b8bbfd1e170baf202bf27464f01e855"
    MANIFEST = "45a808f104425e2437b79537a3b8c231a7b644510ba2ce16fcc5ed32292877d3"

    SCHEMA = "recover.gold.reporting.1"
    START = 1796063400
    FAMILIES = ("mark_trend_pullback", "mark_swing_continuation", "mark_structure_breakout",
                "mark_volatility_expansion", "mark_vwap_mean_reversion", "mark_opening_range_breakout")
    SCOPE = dict(symbol="XAUTUSD", environment="delta_india_demo", execution_effect="none")
    PAGES = ("overview","terminal","strategies","intelligence","analytics","wallet","control")


    def check(condition):
        if not condition:
            raise ValueError("unverified reporting input")


    def number(x):
        return type(x) in (float, int) and isfinite(x)


    def iso(t):
        return datetime.fromtimestamp(t,timezone.utc).isoformat().replace("+00:00","Z") if number(t) else None


    def fresh(t, now, ttl=60):
        return number(t) and 0 <= now-t <= ttl


    def encode(value):
        return json.dumps(value,allow_nan=False,sort_keys=True,separators=(",",":")).encode()


    def total(rows, key):
        if not rows or any(not number(t.get(key)) for t in rows):
            return None
        return float(sum(Decimal(str(t[key])) for t in rows))


    def summarize(rows):
        return dict(closed=len(rows), net_usd=total(rows,"net_usd"), gross_usd=total(rows,"gross_usd"),
                    fees_usd=total(rows,"fees_usd"), funding_usd=total(rows,"funding_usd"),
                    wins=sum(t["net_usd"]>0 for t in rows),
                    latest_exit=iso(max((t["closed_at"] for t in rows),default=None)))

    def validate(doc,now=None):
        now = time.time() if now is None else now
        check(doc["schema"]==SCHEMA and all(doc.get(k)==v for k,v in SCOPE.items()))
        check(doc["release"]["commit"]==COMMIT and doc["release"]["manifest"]==MANIFEST)
        check(fresh(doc["as_of"],now) and (not doc["runtime_fresh"] or fresh(doc["observed_at"],now)))
        check(doc["snapshot_id"]==sha256(encode({k:v for k,v in doc.items() if k!="snapshot_id"})).hexdigest())
        check(doc["performance"]==summarize(doc["trades"]) and set(doc["modes"])==set(FAMILIES))
        return doc

    TARGET = Path("/var/lib/recover-gold-reporting/current.json")
    LIMIT = 4_000_000

    def read(path=TARGET,now=None):
        if path.resolve()!=path:
            raise ValueError("invalid path")
        with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as stream:
            st=os.fstat(stream.fileno())
            parent=path.parent.stat()
            if (not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>LIMIT
                    or st.st_uid!=parent.st_uid or st.st_mode&0o037 or parent.st_mode&0o022):
                raise ValueError("invalid snapshot")
            return validate(json.loads(stream.read(LIMIT+1)),now)


    def safe(reader=read):
        try:
            return reader()
        except (OSError,ValueError,KeyError,TypeError,OverflowError,AttributeError,RecursionError):
            return None

    def metrics(s):
        return dict(snapshot_id=s["snapshot_id"], as_of_utc=s["as_of_utc"],account_scope=s["account_scope"],
                    release=s["release"],controller=s["controller"],position_state=s["position_state"],
                    scanner_fresh=s["scanner_fresh"], policy_revision=s["policy_revision"],
                    modes=s["modes"],performance=s["performance"])

    CHECKS = {"current_exposure_verified","demo_account","entry_control","exclusive_controller",
              "no_inflight_submission","protective_management","runtime_release_verified","state_fresh"}


    def health(legacy, manager, reader=read, clock=time.time):
        # No generic report, cached or live, can serve as approval or a control.
        out = dict(legacy, execution_effect="none",operation_authorized=False,
                   execution_readiness="unconfirmed",reporting=None,
                   limitation="Current Gold observation only. Historical attribution and control authority are separate.")
        snap = safe(reader)
        if snap is not None:
            out["reporting"] = metrics(snap)
        try:
            evidence = manager.inspect("gold_control_observe",dict(action="gold_postdeploy_verify",
                                       commit_sha=COMMIT,manifest_sha256=MANIFEST))
        except (OSError,RuntimeError,PermissionError,ValueError,KeyError,TimeoutError):
            evidence = None
        now = clock()
        bound = (isinstance(evidence,dict) and evidence.get("action")=="gold_postdeploy_verify"
                 and evidence.get("symbol")=="XAUTUSD" and evidence.get("environment")=="demo"
                 and evidence.get("commit_sha")==COMMIT and evidence.get("manifest_sha256")==MANIFEST
                 and evidence.get("execution_effect")=="none" and evidence.get("operation_authorized") is False
                 and fresh(evidence.get("observed_at"),now,30) and type(evidence.get("checks"))==dict
                 and set(evidence["checks"])==CHECKS and all(type(x)==bool for x in evidence["checks"].values()))
        out["exact_checks"] = evidence["checks"] if bound else None
        out["exact_observed_at"] = evidence["observed_at"] if bound else None
        current = bool(snap and snap["runtime_fresh"] and fresh(snap["observed_at"],now))
        out.update(runtime_fresh=current, runtime_age_seconds=now-snap["observed_at"] if current else None,
                   controller_status=snap["controller"] if current else "unknown")
        if "reported_controller_status" in out:
            out["reported_controller_status"]=out["controller_status"] if current else None
        if current and bound and evidence.get("status")=="observed" and all(evidence["checks"].values()):
            out["execution_readiness"]="postconditions_verified"
            out["broker_position_state"]=snap["position_state"]
            out["protective_management_state"]="verified_at_observation"
        return out


    def reconciliation(original, reader=read):
        # Retain the original exact check status and digest unmodified. No inference
        # about account-wide history from a smaller execution-journal cohort.
        s=safe(reader)
        if s and original.get("commit_sha")==COMMIT and original.get("manifest_sha256")==MANIFEST:
            return dict(original,execution_journal=metrics(s),accounting_pending=s["pending"],
                        undated=s["undated"],history_scope="Gold operational journal since 2026-12-01 IST",
                        reconciliation_warning=original.get("status")!="observed")
        return original


    def wrap(tool,manager,reader=read,clock=time.time):
        from functools import wraps
        if manager is None:
            return tool
        if tool.__name__ in ("gold_execution_health","gold_control_status"):
            @wraps(tool)
            def report():
                return health(tool(),manager,reader,clock)
            return report
        if tool.__name__=="gold_reconcile":
            @wraps(tool)
            def historical(*args,**kwargs):
                return reconciliation(tool(*args,**kwargs),reader)
            return historical
        return tool

    return wrap(tool,manager)

def register(server, release_manager=None, operation_manager=None):
    from functools import wraps
    import inspect
    mutations = {"apply_patch", "git_commit", "run_tests", "restart_service", "database_backup",
                 "create_snapshot", "disk_cleanup", "install_dependency",'start_service','stop_service',
                 'configure_engine','backup_host_database','cleanup_host_cache'}
    mutations.update(('switch_source_branch','run_test_profile','gold_release_register','gold_entry_pause','gold_checkpoint','gold_release_deploy','gold_release_rollback','gold_resume'))
    def approved(tool):
        @wraps(tool)
        def invoke(*args, **kwargs):
            bound = inspect.signature(tool).bind(*args, **kwargs)
            bound.apply_defaults()
            parameters = dict(bound.arguments)
            operation=tool.__name__
            if tool.__name__ == "restart_service":
                parameters = {"service":read_service(parameters["name"]),'action':'restart'}
                operation='host_service'
            if tool.__name__ in ('start_service','stop_service'):
                parameters={'service':read_service(parameters['name']),'action':tool.__name__.split('_')[0]}
                operation='host_service'
            operation={'configure_engine':'host_configure','backup_host_database':'host_database_backup',
                       'cleanup_host_cache':'host_cleanup'}.get(operation,operation)
            if tool.__name__ == "disk_cleanup" and parameters["profile"] == "package_cache_and_old_journal":
                raise ValueError("use operations_cache; host journal cleanup is not implemented")
            return operation_manager.request(operation, parameters)
        return invoke
    def signed_release(tool):
        @wraps(tool)
        def invoke(commit_sha):
            source = ref(os.environ["RECOVER_ADMIN_COMMIT"])
            action = "upgrade_admin" if tool.__name__ == "deploy_version" else "rollback_version"
            return release_manager.request(action, ref(commit_sha), source)
        return invoke
    for tool in TOOLS:
        registered = approved(tool) if operation_manager is not None and tool.__name__ in mutations else tool
        if release_manager is not None and tool.__name__ in ("deploy_version", "rollback_version"):
            registered = signed_release(tool)
        if tool.__name__ == "admin_capabilities":
            def capabilities():
                """Report separately provisioned release and administrative execution paths."""
                names = [t.__name__ for t in TOOLS]
                if release_manager is not None: names += ["request_release", "execute_release", "release_status"]
                if operation_manager is not None:
                    from shell_tools import TOOL_NAMES
                    names += ["sync_source", "execute_operation", "operation_status",'host_resources','engine_configuration','host_database_inspect',*TOOL_NAMES]
                mode='pending_local_approval'
                if operation_manager is not None:
                    try:mode=operation_manager.authorization_mode()
                    except (AttributeError,OSError,RuntimeError,KeyError):mode='unverified'
                    if mode not in ('authenticated_connector','transaction_bound_passkey'):mode='unverified'
                return {"version":VERSION,"tools":names,"tool_count":len(names),
                        "transport_tools_reported_separately":True,
                        "approval_mode":mode,
                        "release_execution_connected":release_manager is not None,
                        "administrative_execution_connected":operation_manager is not None,
                        "executor_resources_require_provisioning":True,"execution_effect":"none"}
            capabilities.__name__ = "admin_capabilities"
            registered = capabilities
        if operation_manager is not None and tool.__name__=='audit_history':
            def history():
                """Read durable execution claims and recorded effects without repeating operations."""
                return operation_manager.history()
            history.__name__='audit_history';registered=history
        if operation_manager is not None and tool.__name__=='service_diagnostics':
            def diagnostics(name:str,minutes:int=60):
                """Read bounded journal aggregates through the root-provisioned diagnostic handler."""
                read_service(name)
                if type(minutes) is not int or not 1<=minutes<=1440:raise ValueError('invalid diagnostic window')
                return operation_manager.inspect('diagnostics',dict(service=name,minutes=minutes))
            diagnostics.__name__='service_diagnostics';registered=diagnostics
        if operation_manager is not None and tool.__name__=='gold_release_verify':
            def verify_gold(commit_sha:str,manifest_sha256:str):
                """Verify exact root-provisioned Gold review candidate, never deploy."""
                ref(commit_sha)
                if not re.fullmatch('[0-9a-f]{64}',manifest_sha256):raise ValueError('exact manifest digest required')
                return operation_manager.inspect('gold_release_verify',dict(commit_sha=commit_sha,manifest_sha256=manifest_sha256))
            verify_gold.__name__='gold_release_verify';registered=verify_gold
        if operation_manager is not None and tool.__name__=='gold_reconcile':
            def reconcile_gold(commit_sha:str,manifest_sha256:str):
                """Read authenticated historical attribution and journal observations, never mutate."""
                ref(commit_sha)
                if not re.fullmatch('[0-9a-f]{64}',manifest_sha256):raise ValueError('exact manifest digest required')
                return operation_manager.inspect('gold_control_observe',dict(action='gold_reconcile',commit_sha=commit_sha,manifest_sha256=manifest_sha256))
            reconcile_gold.__name__='gold_reconcile';registered=reconcile_gold
        if operation_manager is not None and tool.__name__=='gold_postdeploy_verify':
            def observe_gold(commit_sha:str,manifest_sha256:str,action:str='gold_postdeploy_verify'):
                """Read authenticated postconditions or operation prerequisites and exact state binding."""
                from host_operation_spec import GOLD_MUTATIONS
                ref(commit_sha)
                if not re.fullmatch('[0-9a-f]{64}',manifest_sha256) or action not in ('gold_postdeploy_verify',*GOLD_MUTATIONS):raise ValueError('exact Gold operation required')
                return operation_manager.inspect('gold_control_observe',dict(action=action,commit_sha=commit_sha,manifest_sha256=manifest_sha256))
            observe_gold.__name__='gold_postdeploy_verify';registered=observe_gold
        if tool.__name__ == 'project_blocker_report':
            def blocker_report():
                return _project_blocker_report(operation_manager, release_manager)
            blocker_report.__name__ = 'project_blocker_report'
            blocker_report.__doc__ = project_blocker_report.__doc__
            registered = blocker_report
        if tool.__name__ == 'gold_execution_health':
            def ema_health():
                """Observe Clean Gold EMA runtime without granting control authority."""

                try:
                    result = _gold_diagnostic_export('gold_execution_health')
                except (OSError, ValueError, RuntimeError,
                        KeyError, TypeError) as exc:
                    result = {
                        'status': 'unavailable',
                        'error_type': type(exc).__name__,
                        'runtime_path_matched': False,
                        'deployment_authorized': False,
                        'execution_effect': 'none',
                    }
                result.update(
                    engine="Clean Gold EMA",
                    strategy="ema_multiframe",
                    environment="delta_india_demo",
                    operation_authorized=False,
                    execution_effect="none",
                    execution_readiness="unconfirmed",
                    exact_checks=None,
                    exact_observed_at=None
                )
                return result
            ema_health.__name__ = "gold_execution_health"
            registered = ema_health
        elif tool.__name__ == 'gold_reconcile':
            registered = _bind_gold_report(registered, operation_manager)
        server.tool()(registered)
    if operation_manager is not None:
        from shell_tools import register as register_shell
        register_shell(server,operation_manager)
        def host_resources():
            """Report actual configured host resources; registration alone does not prove provisioning."""
            return operation_manager.inspect('capabilities',{})
        def engine_configuration(resource:str):
            """Read only administrator-allowlisted non-sensitive configuration keys."""
            identifier(resource)
            return operation_manager.inspect('inspect_config',dict(resource=resource))
        def host_database_inspect(resource:str):
            """Read schema and integrity of a root-provisioned SQLite snapshot; no arbitrary SQL."""
            identifier(resource)
            return operation_manager.inspect('inspect_database',dict(resource=resource))
        for handler in (host_resources,engine_configuration,host_database_inspect):server.tool()(handler)
        def sync_source(commit_sha: str):
            """Request approved synchronization of the separate operations checkout."""
            return operation_manager.request("sync_source", {"commit_sha":ref(commit_sha)})
        def execute_operation(request_id: str, fingerprint: str):
            """Consume the exact passkey approval once and execute an administrative operation."""
            if any(not re.fullmatch("[0-9a-f]{64}", v) for v in (request_id,fingerprint)):
                raise ValueError("invalid operation approval binding")
            return operation_manager.execute(request_id, fingerprint)
        def operation_status(request_id: str):
            """Read a durable execution receipt without repeating the operation."""
            if not re.fullmatch("[0-9a-f]{64}", request_id): raise ValueError("invalid request")
            return operation_manager.status(request_id)
        for tool in (sync_source,execute_operation,operation_status): server.tool()(tool)
    # Explicit trusted startup injection only; never accept configuration from MCP.
    if release_manager is not None:
        def request_release(action: str, commit_sha: str, from_commit: str = ""):
            """Request passkey approval for an isolated signed release operation."""
            return release_manager.request(action,ref(commit_sha),ref(from_commit) if from_commit else None)
        def execute_release(request_id: str, fingerprint: str, action: str):
            """Consume a matching passkey approval for an isolated release."""
            if any(not re.fullmatch(r"[0-9a-f]{64}",v) for v in (request_id,fingerprint)):
                raise ValueError("invalid approval binding")
            return release_manager.execute(request_id,fingerprint,action)
        def release_status(commit_sha: str):
            """Check isolated active release and independent health response."""
            return release_manager.status(ref(commit_sha))
        for tool in (request_release,execute_release,release_status):
            server.tool()(tool)

if __name__=="__main__":
    from mcp.server.fastmcp import FastMCP
    server=FastMCP("TB2.0 Admin")
    config=os.environ.get("TB2_ADMIN_RELEASE_CONFIG")
    manager=None
    if config:
        from approval_release_startup import load
        manager=load(config)
    register(server,manager)
    server.run(transport="stdio")

