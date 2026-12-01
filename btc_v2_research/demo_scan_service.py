"""Continuous decision scanning with injected snapshot provider; no writes."""
import json,time,threading
from btc_v2_research.demo_controller import cycle

def run(provider,emit,*,interval=15,stop=None,clock=time.monotonic,max_cycles=None):
    if not 1<=interval<=300:
        raise ValueError("invalid scanning interval")
    stop=stop or threading.Event()
    failures=0
    count=0
    while not stop.is_set() and (max_cycles is None or count<max_cycles):
        started=clock()
        count+=1
        try:
            inputs=provider()
            decision=cycle(**inputs)
            # Do not emit account identifiers, credentials or raw exchange data.
            emit(dict(event="btc_v3_scan",cycle=count,action=decision["action"],
                      reason=decision["reason"],execution_eligible=False))
            failures=0
        except Exception as exc:
            failures+=1
            emit(dict(event="btc_v3_scan_failure",cycle=count,
                      error_type=type(exc).__name__,execution_eligible=False))
        if max_cycles is not None and count>=max_cycles:
            break
        delay=max(0,interval-(clock()-started))
        if failures:
            delay=max(delay,min(300,interval*2**min(failures,5)))
        stop.wait(delay)

def emit_json(record):
    print(json.dumps(record,allow_nan=False,separators=(",",":")),flush=True)
