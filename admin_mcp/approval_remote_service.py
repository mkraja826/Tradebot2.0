"""Offline service candidate. Root-owned configuration and preprovisioned DB required."""
import json
import logging
import signal
import socket
import sqlite3
from pathlib import Path
from contextlib import closing
from approval_remote_transport import handle,server_context,pins

def main():
    cfg=json.loads(Path("/etc/recover-retention/config.json").read_text())
    ctx=server_context(cfg["ca"],cfg["cert"],cfg["key"])
    if pins(cfg["writer"]) & pins(cfg["bootstrapper"]):
        raise ValueError("overlapping roles")
    config=dict(revoked=cfg["revoked"],writer=cfg["writer"],bootstrapper=cfg["bootstrapper"],archive_id=cfg["archive_id"],signer_key=Path(cfg["signer_public"]).read_bytes(),receipt_key=Path(cfg["receipt_private"]).read_bytes())
    database="file:/var/lib/recover-retention/retention.sqlite?mode=rw"
    with closing(sqlite3.connect(database,uri=True,timeout=1)) as db:
        if db.execute("PRAGMA quick_check").fetchone()!=("ok",): raise RuntimeError("retention integrity failure")
    stopping=False
    def stop(*args):
        nonlocal stopping
        stopping=True
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
        listener.bind((cfg["bind"],cfg["port"]))
        listener.listen(16)
        serve(listener,ctx,database,config,lambda: stopping)

def serve(listener,ctx,database,config,stopping):
        listener.settimeout(1)
        while not stopping():
            try: raw,_=listener.accept()
            except TimeoutError: continue
            with raw:
                try:
                    with closing(sqlite3.connect(database,uri=True,timeout=1)) as db:
                        handle(raw,ctx,db,**config)
                except Exception:
                    logging.warning("retention request rejected")
if __name__=="__main__":
    main()
