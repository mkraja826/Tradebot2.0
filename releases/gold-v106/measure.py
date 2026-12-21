"""Measure actual captured scan projections without any operational paths."""
from pathlib import Path
import json,sqlite3,sys,tempfile,hashlib
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from research.gold_v23.decision_evidence import Store,decode
from research.gold_v23.evidence_retention import archive,inspect
with tempfile.TemporaryDirectory() as folder:
    p=Path(folder)
    store=Store(p/"observations"/"scans.sqlite",reserve=0)
    n=0
    with store.connect() as db,open(sys.argv[1],"rb") as f:
        while chunk:=f.read(4):
            buf=f.read(int.from_bytes(chunk,"little"));row=decode(buf)
            db.execute("insert into scans(at,boundary,outcome,payload) values(?,?,?,?)",
                       (row["at"],row["boundary"],row["status"],buf))
            n+=1
    db.close()
    info=inspect(store)
    assert n==1843
    stats=archive(store,p/"measure.gz",0,info["latest"]+1)
    assert stats["rows"]==n
    daily=info["allocated_bytes"]*5760/n
    print(json.dumps(dict(rows=n,**info,archive=stats,daily=daily,monthly_unbounded=daily*30),indent=2))
