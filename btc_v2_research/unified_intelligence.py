"""Read-only observation registry. Does not authorize execution."""
from copy import deepcopy
import math
import threading

MAX_AGE = {
    "flow":30, "book":10, "oi":20, "funding":120,
    "liquidations":60, "spot_reference":15, "positioning":900,
    "macro":3600, "institutional":3600, "events":3600, "etf":3600,
}

class Registry:
    def __init__(self):
        self._lock=threading.RLock()
        self._rows={}
        self._errors={}
        self._generation=0

    def reset_market(self):
        with self._lock:
            self._generation+=1
            for name in ("flow","book","oi","funding","liquidations"):
                self._rows.pop(name,None)
                self._errors[name]="session_reset"
            return self._generation

    def publish(self,name,value,received,generation=None):
        if name not in MAX_AGE or not math.isfinite(received):
            raise ValueError("invalid_observation")
        with self._lock:
            if name in ("flow","book","oi","funding","liquidations") and generation!=self._generation:
                return False
            if value is None:
                self._rows.pop(name,None)
                self._errors[name]="unavailable"
                return True
            stamp=float(value["available_at"])
            event=float(value.get("event_time",stamp))
            if not all(map(math.isfinite,(stamp,event))) or not event<=stamp<=received:
                raise ValueError("invalid_observation_clock")
            previous=self._rows.get(name)
            if previous and stamp<previous["available_at"]:
                return False
            self._rows[name]=deepcopy(value)
            self._errors.pop(name,None)
            return True

    def snapshot(self,now):
        if not math.isfinite(now):
            raise ValueError("invalid_clock")
        with self._lock:
            values,diagnostics={},{}
            for name,age in MAX_AGE.items():
                row=self._rows.get(name)
                if row is None:
                    reason=self._errors.get(name,"not_collected")
                elif not 0<=now-row["available_at"]<=age:
                    reason="stale_or_future"
                elif name in ("flow","book","oi","funding","liquidations") and not 0<=now-row.get("event_time",row["available_at"])<=age:
                    reason="event_stale_or_future"
                else:
                    reason=None
                values[name]=deepcopy(row) if reason is None else None
                diagnostics[name]={"status":"available" if reason is None else "unavailable","reason":reason}
            return dict(observations=values,diagnostics=diagnostics,
                        available_count=sum(v is not None for v in values.values()),
                        feature_count=len(MAX_AGE),execution_authorized=False,
                        exchange_completeness_verified=False)
