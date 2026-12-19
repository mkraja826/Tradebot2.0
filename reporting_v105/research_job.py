"""Oneshot replacement for the two retired multi-symbol command lines."""
import hashlib
import json
import sys
import time
from pathlib import Path
from importlib import import_module

JOBS={
    "outcome_learning":("10cf9b9","159bed0fcb50669a3de5c9247476b42290cf2a010ea0b0000d3ba76a9a046c69"),
    "memory_comparison":("fb6c4f5","c55616e2548d1607cdd541a04f825ee7aa593992158c08acfc834ac5cb2df545"),
}


def run(name,runner):
    base=Path("/var/lib/recover-trading")
    args=[str(base/"demo"),str(base/name.replace("_","-"))]
    if name=="memory_comparison":
        args.append(str(base/"outcome-learning"))
    elif name!="outcome_learning":
        raise ValueError("unknown job")
    result=runner(*args,"XAUTUSD",int(time.time()))
    if result.get("status")!="observed":
        raise RuntimeError("research observations unavailable")
    return dict(symbol="XAUTUSD",status="observed",scope="historical_research",
                lesson_count=result.get("lesson_count"),horizons=result.get("horizons"),
                execution_effect="none")


if __name__=="__main__":
    name=sys.argv[1]
    release,digest=JOBS[name]
    root=Path("/opt/recover-trading/releases")/release
    source=root/"recover_trading"/(name+".py")
    if source.resolve()!=source or hashlib.sha256(source.read_bytes()).hexdigest()!=digest:
        raise RuntimeError("research release mismatch")
    sys.path.insert(0,str(root))
    module=import_module("recover_trading."+name)
    if Path(module.__file__)!=source:
        raise RuntimeError("unexpected research import")
    print(json.dumps(run(name,module.run),allow_nan=False))
