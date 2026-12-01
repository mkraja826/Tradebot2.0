"""Opt-in research runner; no trading or service installation."""
import argparse
import json
import shutil
import sqlite3
import time
from pathlib import Path
from btc_v2_research.collector import collect_all
from btc_v2_research.storage import ResearchStore
from btc_v2_research.oi_history import compare

INTERVAL = 15
MIN_FREE = 512 * 1024 * 1024

def cycle(store, directory, collect=collect_all, disk=shutil.disk_usage):
    free = disk(directory).free
    qa = {"mode":"public_research_only","disk_free_bytes":free}
    if free < MIN_FREE:
        return {**qa,"status":"disk_pressure","collection_attempted":False}
    try:
        report = collect()
        captured = time.time()
        if "providers" in report:
            report["oi_history"] = compare(store, report, captured)
        store.append(report)
        return {**qa,"status":"complete" if report["recent_count"]==report["expected_count"] else "degraded",
                "collection_attempted":True,"snapshot":report,"provider_health":store.health()}
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        return {**qa,"status":"failed","collection_attempted":True,"error":type(exc).__name__}

def run(directory, continuous=False):
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root).free < MIN_FREE:
        print(json.dumps({"status":"disk_pressure","collection_attempted":False}),flush=True)
        return 1
    store = ResearchStore(root)
    try:
        while True:
            start = time.monotonic()
            result = cycle(store,root)
            print(json.dumps(result,allow_nan=False),flush=True)
            if not continuous:
                return 0 if result["status"]=="complete" else 1
            # No overlapping cycles or catch-up bursts.
            time.sleep(max(0,INTERVAL-(time.monotonic()-start)))
    finally:
        store.close()

if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--directory",required=True)
    parser.add_argument("--continuous",action="store_true")
    args=parser.parse_args()
    raise SystemExit(run(args.directory,args.continuous))
