"""Historical OI comparisons from research snapshots, never trading records."""
import json
from btc_v2_research.derivatives import oi_change

WINDOWS = (60,300,900,3600)

def compare(store, current, captured, tolerance=30):
    output={}
    for row in current["providers"]:
        provider=row["provider"]
        latest=row.get("derivatives")
        if not latest:
            continue
        output[provider]={}
        for window in WINDOWS:
            target=captured-window
            result={"change_pct":None,"status":"missing_baseline"}
            # Only use observations at or before the target, never future samples.
            records=store.db.execute(
                "SELECT captured,payload FROM research_snapshots WHERE captured BETWEEN ? AND ? ORDER BY captured DESC,id DESC",
                (target-tolerance,target))
            for timestamp,payload in records:
                baseline=next((r.get("derivatives") for r in json.loads(payload)["providers"] if r["provider"]==provider),None)
                if not baseline:
                    continue
                change=oi_change(baseline,latest)
                if change is not None:
                    result={"change_pct":change,"status":"observed_comparison","elapsed_seconds":captured-timestamp,
                            "timestamp_basis":"local_capture_not_exchange_event"}
                    break
            output[provider][str(window)]=result
    return output
