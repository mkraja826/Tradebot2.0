"""Idempotent projection into the existing independent strategy memory.

Separate commit domains: ledger commit precedes a local delivery marker. An
interrupted marker write repeats the exact existing Ledger.record operation.
A projection warning never changes entry settings or execution enablement.
"""
from contextlib import closing
from pathlib import Path
from hashlib import sha256
from . import strategy_memory as memory,shadow_trading as sh
from .arbitration import Candidate
from .execution_contract import warning


def sync(journal,path,*,limit=100):
    path=Path(path).absolute()
    if (path.parent!=journal.path.parent or not path.name.startswith("v23-learning-")
        or path.suffix!=".sqlite" or any(p.is_symlink() for p in (path,*path.parents))
        or type(limit) is not int or not 1<=limit<=1000):raise ValueError("dedicated_operational_learning_required")
    out=dict(recorded=0,warnings=[],execution_effect="none")
    try:
        with closing(journal.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");journal.state(db)
            db.execute("CREATE TABLE IF NOT EXISTS learning_delivery(entry_id TEXT PRIMARY KEY,payload_sha256 TEXT NOT NULL)")
        with closing(journal.connect(True)) as db:
            db.create_function("payload_sha",1,lambda raw:sha256(raw.encode()).hexdigest(),deterministic=True)
            rows=db.execute("SELECT c.entry_id,c.payload FROM closed c LEFT JOIN learning_delivery d ON c.entry_id=d.entry_id WHERE d.entry_id IS NULL OR d.payload_sha256!=payload_sha(c.payload) ORDER BY c.rowid LIMIT ?",(limit,)).fetchall()
        with memory.Ledger(path,account_id=journal.scope.account_id,environment=journal.scope.environment,symbol=journal.scope.symbol) as ledger:
            for cid,raw in rows:
                try:
                    row=sh.loads(raw);e=row.get("learning_evidence")
                    if row.get("entry_id")!=cid or e and e["episode"].trade_id!=cid:raise ValueError("learning_owner_mismatch")
                    if not e:
                        out["warnings"].append(warning("learning_evidence_unavailable"))
                    else:
                        f=e["features"];c=Candidate(row["family"],f.boundary,e["setup"])
                        status=ledger.record(e["episode"],c,f)
                        out["recorded"]+=status=="recorded"
                    with closing(journal.connect()) as db,db:
                        journal.state(db);db.execute("INSERT OR REPLACE INTO learning_delivery VALUES(?,?)",(cid,sha256(raw.encode()).hexdigest()))
                except Exception:out["warnings"].append(warning("learning_projection_discrepancy"))
    except Exception:out["warnings"].append(warning("learning_projection_unavailable"))
    return out
