"""M23 read-only Linux resource and scoped demo health monitoring.

Explicit paths only, no recursive scan, shell, broker, service or deletion
authority. Optional provider supplies scoped service and market timestamps.
Database size samples are kept in a bounded in-process cache, never persisted.
"""
from dataclasses import dataclass
from pathlib import Path
from collections import deque
from threading import Lock
import os
import stat
import time
from .contracts import finite
from .strategy_memory import scope

VERSION="gold-v23-system-monitor.1"
MIB=1024**2
MAX_FILES=32
MAX_SAMPLES=120

@dataclass(frozen=True)
class Health:
    account_id:str
    environment:str
    symbol:str
    observed_at:int
    service_running:bool|None=None
    service_restarts:int|None=None
    market_observed_at:int|None=None
    scanner_observed_at:int|None=None
    controller_status:str|None=None

@dataclass(frozen=True)
class Database:
    name:str
    path:Path

@dataclass(frozen=True)
class Thresholds:
    disk_percent:float=80
    disk_free_bytes:int=2*1024**3
    memory_percent:float=85
    cpu_percent:float=90
    market_age_seconds:int=60
    scanner_age_seconds:int=60
    health_age_seconds:int=60
    database_growth_bytes_per_hour:int=100*MIB

def timestamp(x):
    return type(x) is int and x>=0

def count(x):
    return type(x) is int and x>=0

def percent(x):
    return finite(x) and 0<=x<=100

def read_cpu(path):
    with path.open("r",encoding="ascii") as f:
        parts=f.readline().split()
    if len(parts)<5 or parts[0]!="cpu":
        raise ValueError("invalid_cpu")
    # Linux guest counters already included in user/nice.
    vals=[int(x) for x in parts[1:9]]
    if min(vals)<0: raise ValueError("invalid_cpu")
    total=sum(vals); idle=vals[3]+(vals[4] if len(vals)>4 else 0)
    return total,idle

def read_memory(path):
    values={}
    with path.open("r",encoding="ascii") as f:
        for line in f:
            name,_,rest=line.partition(":")
            if name in ("MemTotal","MemAvailable"):
                parts=rest.split()
                if len(parts)!=2 or parts[1]!="kB": raise ValueError("invalid_memory")
                values[name]=int(parts[0])*1024
    total=values["MemTotal"]; available=values["MemAvailable"]
    if not 0<=available<=total or total<=0: raise ValueError("invalid_memory")
    return dict(total_bytes=total,available_bytes=available,used_bytes=total-available,
                used_percent=100*(total-available)/total)

def safe_stat(path):
    # Reject symlinks in any existing path component. Only stat regular files.
    if any(p.is_symlink() for p in (path,*path.parents)):
        raise ValueError("symlink_path")
    info=path.stat()
    if not stat.S_ISREG(info.st_mode): raise ValueError("not_regular_file")
    return info

def file_sizes(path):
    main=safe_stat(path)
    logical=main.st_size; allocated=main.st_blocks*512
    sidecars={}
    for suffix in ("-wal","-shm","-journal"):
        try:
            x=safe_stat(Path(str(path)+suffix))
        except FileNotFoundError:
            continue
        sidecars[suffix]=x.st_size
        logical+=x.st_size; allocated+=x.st_blocks*512
    return dict(main_bytes=main.st_size,sidecar_bytes=sum(sidecars.values()),
                logical_bytes=logical,allocated_bytes=allocated,sidecars=sidecars)

class Monitor:
    def __init__(self,*,account_id,environment,symbol,disk_path,databases=(),
                 health_provider=None,thresholds=Thresholds(),proc_root="/proc",
                 monotonic=time.monotonic):
        self.account=scope(account_id,environment,symbol)
        self.disk_path=Path(disk_path).absolute()
        self.proc=Path(proc_root).absolute()
        if (not isinstance(thresholds,Thresholds)
            or not all(percent(x) and x>0 for x in (thresholds.disk_percent,thresholds.memory_percent,thresholds.cpu_percent))
            or not all(type(x) is int and x>0 for x in (thresholds.disk_free_bytes,thresholds.market_age_seconds,
                thresholds.scanner_age_seconds,thresholds.health_age_seconds,thresholds.database_growth_bytes_per_hour))):
            raise ValueError("invalid_thresholds")
        self.thresholds=thresholds
        self.databases=tuple(databases)
        if (len(self.databases)>MAX_FILES or any(not isinstance(x,Database)
            or not isinstance(x.name,str) or not 1<=len(x.name)<=64
            or not isinstance(x.path,Path) or not x.path.is_absolute() for x in self.databases)
            or len({x.name for x in self.databases})!=len(self.databases)
            or len({x.path for x in self.databases})!=len(self.databases)):
            raise ValueError("invalid_database_configuration")
        if health_provider is not None and not callable(health_provider):
            raise ValueError("invalid_health_provider")
        self.health_provider=health_provider
        self.monotonic=monotonic
        self.lock=Lock()
        self.cpu_prior=None
        self.samples={x.name:deque(maxlen=MAX_SAMPLES) for x in self.databases}
    def report(self,*,as_of):
        if not timestamp(as_of): raise ValueError("invalid_as_of")
        with self.lock:
            return self._report(as_of)
    def _report(self,now):
        t=self.thresholds; warnings=[]
        def warn(code,component):
            warnings.append(dict(code=code,component=component,severity="warning"))
        disk=None;memory=None;cpu=None;health=None;rows=[]
        try:
            if any(p.is_symlink() for p in (self.disk_path,*self.disk_path.parents)):
                raise ValueError("symlink_disk")
            d=os.statvfs(self.disk_path)
            total=d.f_blocks*d.f_frsize; free=d.f_bavail*d.f_frsize
            used=(d.f_blocks-d.f_bfree)*d.f_frsize
            if total<=0 or min(free,used)<0 or used+free>total:
                raise ValueError("invalid_disk")
            disk=dict(total_bytes=total,available_bytes=free,used_bytes=used,
                      reserved_bytes=total-used-free,used_percent=100*used/total)
            if disk["used_percent"]>=t.disk_percent: warn("disk_usage_high","disk")
            if free<t.disk_free_bytes: warn("disk_free_low","disk")
        except (OSError,ValueError,ArithmeticError):
            warn("disk_unavailable","disk")
        try:
            memory=read_memory(self.proc/"meminfo")
            if memory["used_percent"]>=t.memory_percent: warn("memory_usage_high","memory")
        except (OSError,ValueError,KeyError,ArithmeticError):
            warn("memory_unavailable","memory")
        try:
            total,idle=read_cpu(self.proc/"stat")
            tick=self.monotonic()
            if not finite(tick): raise ValueError("invalid_clock")
            if self.cpu_prior is not None:
                prev_total,prev_idle,prev_tick=self.cpu_prior
                dt=total-prev_total; di=idle-prev_idle
                if tick-prev_tick>=1 and dt>0 and 0<=di<=dt:
                    cpu=dict(used_percent=100*(dt-di)/dt,interval_seconds=tick-prev_tick)
                    if cpu["used_percent"]>=t.cpu_percent: warn("cpu_usage_high","cpu")
                else: warn("cpu_interval_unavailable","cpu")
            else: warn("cpu_baseline_pending","cpu")
            if self.cpu_prior is None or tick-self.cpu_prior[2]>=1 or tick<self.cpu_prior[2]:
                self.cpu_prior=(total,idle,tick)
        except (OSError,ValueError,ArithmeticError,TypeError):
            self.cpu_prior=None;warn("cpu_unavailable","cpu")
        for item in self.databases:
            try:
                size=file_sizes(item.path)
                history=self.samples[item.name]
                growth=None;interval=None;delta=None
                if history and now<history[-1][0]:
                    history.clear();warn("database_clock_reset",item.name)
                if history and now-history[0][0]>=60:
                    first_at,first_size=history[0]
                    interval=now-first_at
                    delta=size["logical_bytes"]-first_size
                    growth=delta*3600/interval
                    if growth>=t.database_growth_bytes_per_hour:
                        warn("database_growth_high",item.name)
                else: warn("database_growth_baseline_pending",item.name)
                if not history or now-history[-1][0]>=60:
                    history.append((now,size["logical_bytes"]))
                rows.append(dict(name=item.name,**size,growth_bytes_per_hour=growth,
                                 growth_interval_seconds=interval,growth_delta_bytes=delta,
                                 sample_count=len(history)))
            except (OSError,ValueError,ArithmeticError):
                self.samples[item.name].clear()
                rows.append(dict(name=item.name,logical_bytes=None,allocated_bytes=None,growth_bytes_per_hour=None))
                warn("database_unavailable",item.name)
        if not self.databases: warn("database_inventory_unconfigured","databases")
        try:
            h=self.health_provider() if self.health_provider else None
            if (not isinstance(h,Health) or (h.account_id,h.environment,h.symbol)!=(self.account,"delta_india_demo","XAUTUSD")
                or not timestamp(h.observed_at) or h.observed_at>now):
                raise ValueError("invalid_health")
            age=now-h.observed_at
            if age>t.health_age_seconds: warn("service_health_stale","service")
            running=h.service_running if type(h.service_running) is bool else None
            restarts=h.service_restarts if count(h.service_restarts) else None
            if running is not True: warn("service_not_running_or_unknown","service")
            if restarts is None: warn("service_restart_count_unknown","service")
            elif restarts>0: warn("service_restarts_reported","service")
            def freshness(value,threshold,name):
                if not timestamp(value) or value>h.observed_at:
                    warn(name+"_timestamp_unavailable",name);return None
                a=now-value
                if a>threshold: warn(name+"_stale",name)
                return a
            market_age=freshness(h.market_observed_at,t.market_age_seconds,"market_data")
            scanner_age=freshness(h.scanner_observed_at,t.scanner_age_seconds,"scanner")
            controller=h.controller_status if isinstance(h.controller_status,str) and h.controller_status.strip() else None
            if controller is None or controller=="unknown": warn("controller_status_unknown","service")
            health=dict(observed_at=h.observed_at,age_seconds=age,service_running=running,
                service_restarts=restarts,market_age_seconds=market_age,scanner_age_seconds=scanner_age,
                controller_status=controller,execution_readiness="unconfirmed")
        except Exception:
            warn("service_health_unavailable","service")
        known=[r for r in rows if r["logical_bytes"] is not None]
        logical=sum(r["logical_bytes"] for r in known)
        allocated=sum(r["allocated_bytes"] for r in known)
        return dict(version=VERSION,environment="delta_india_demo",symbol="XAUTUSD",as_of=now,
            status="warnings" if warnings else "available",disk=disk,memory=memory,cpu=cpu,
            databases=rows,storage=dict(configured_files=len(rows),observed_files=len(known),
                logical_bytes=logical if known else None,allocated_bytes=allocated if known else None,
                sidecar_bytes=sum(r["sidecar_bytes"] for r in known) if known else None,
                growth_history="bounded_in_process_only",inventory_complete=False),
            health=health,warnings=warnings,execution_effect="none",runtime_connected=False,
            automatic_cleanup=False,automatic_restart=False,trading_shutdown=False)

