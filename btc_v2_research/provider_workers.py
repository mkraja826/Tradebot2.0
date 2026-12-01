"""Independent read-only polling workers; no broker credentials."""
import threading
import time
from btc_v2_research import okx_price_validation, okx_positioning, macro_public, institutional_public

def spot():
    quotes,errors=okx_price_validation.collect()
    now=time.time()
    result=okx_price_validation.reference(quotes,now)
    if result["status"]!="agree":
        return None
    return dict(result,available_at=min(q["received_at"] for q in quotes),errors=errors)

def bundle(collector):
    values,errors=collector()
    valid=[v for v in values.values() if v is not None]
    if not valid:
        return None
    return dict(values=values,errors=errors,
                available_at=min(v["available_at"] for v in valid))

PROVIDERS={
    "spot_reference":(5,spot),
    "positioning":(60,okx_positioning.fetch),
    "macro":(900,lambda:bundle(macro_public.collect)),
    "institutional":(900,lambda:bundle(institutional_public.collect)),
}

def poll(registry,stop,name,interval,fetch):
    while not stop.is_set():
        try:
            value=fetch()
            registry.publish(name,value,time.time())
        except Exception:
            registry.publish(name,None,time.time())
        stop.wait(interval)

def start(registry,stop):
    workers=[]
    for name,(interval,fetch) in PROVIDERS.items():
        worker=threading.Thread(target=poll,args=(registry,stop,name,interval,fetch),
                                name="btc-public-"+name,daemon=True)
        worker.start()
        workers.append(worker)
    return workers
