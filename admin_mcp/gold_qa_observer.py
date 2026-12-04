"""Independent public-data Gold QA; never imports a controller or broker credentials."""
import json,signal,sqlite3,time,threading
from pathlib import Path
from contextlib import closing
from recover_trading.gold_v2_mark_hybrid import observe_mark
from recover_trading.gold_v2_entry_qa import explain
from recover_trading.chart_reference import ReferenceClient
from tradebot.market_data_v3 import public_client
import gold_qa_sanitized_export as exporter
ROOT=Path('/var/lib/tb2-gold-qa-observer')
SOURCE_KIND='independent_public_market_qa'
stop=threading.Event()
def cycle():
    started=int(time.time());snap=[]
    result=observe_mark(public_client(),ReferenceClient(),started,adaptive_entry=True,capture=lambda bars,report:snap.append((bars,report)))
    if len(snap)!=1:raise ValueError('missing_public_snapshot')
    scan=explain(*snap[0]);finished=int(time.time())
    payload={'scan':scan,'provenance':SOURCE_KIND,'source_as_of':started,
             'controller':None,'errors':{},'execution_effect':'none'}
    with closing(sqlite3.connect(ROOT/'entry_qa.sqlite',timeout=5)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS scans(boundary INTEGER,started INTEGER,finished INTEGER,detail TEXT,PRIMARY KEY(boundary,started))')
        db.execute('INSERT INTO scans VALUES(?,?,?,?)',(started//300*300,started,finished,json.dumps(payload,allow_nan=False)))
        db.execute('DELETE FROM scans WHERE started<?',(started-86400,))
    exporter.export()
    status={'source_kind':SOURCE_KIND,'execution_effect':'none','observed_at':finished,
            'source_as_of':started,'data_status':scan.get('data_status'),
            'matches_rule_evaluator':scan.get('matches_engine'),'adaptive_entry':True}
    (ROOT/'status.json').write_text(json.dumps(status,allow_nan=False))
    print(json.dumps(status),flush=True)
def main():
    for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:stop.set())
    while not stop.is_set():
        deadline=time.monotonic()+15
        try:cycle()
        except Exception as e:print(json.dumps({'qa_error_type':type(e).__name__,'execution_effect':'none'}),flush=True)
        stop.wait(max(0,deadline-time.monotonic()))
if __name__=='__main__':main()
