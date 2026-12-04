"""Export bounded, sanitized Gold QA evidence; never write the engine database."""
import json, math, os, re, sqlite3, tempfile, time
from pathlib import Path
SOURCE=Path('/var/lib/tb2-gold-qa-observer/entry_qa.sqlite')
REPORT=Path('/var/lib/tb2-admin/qa/gold-v2-qa.json')
SNAPSHOT=Path('/var/lib/recover-mcp-snapshots/gold-v2/entry_qa.sqlite')
NAME=re.compile(r'[a-z_0-9]{1,64}')
FAMILY=re.compile(r'mark_[a-z_]{1,50}')
ENUMS=('==','>','>=','<','<=','higher_highs_lows','lower_highs_lows')
def scalar(v):
    return v is None or type(v) is bool or (type(v) in (int,float) and math.isfinite(v)) or (type(v) is str and v in ENUMS)
def atomic_json(path,data):
    fd,name=tempfile.mkstemp(prefix='.qa-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(data,f,allow_nan=False,separators=(',',':'));f.flush();os.fsync(f.fileno())
        os.chmod(name,0o640);os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)
def export():
    with sqlite3.connect(SOURCE.as_uri()+'?mode=ro',uri=True,timeout=5) as db:
        db.execute('PRAGMA query_only=ON')
        rows=db.execute('SELECT boundary,started,finished,detail FROM scans ORDER BY started DESC LIMIT 240').fetchall()
    clean=[];scans=[]
    for boundary,started,finished,detail in rows:
        if not all(type(x) in (int,float) and math.isfinite(x) for x in (boundary,started,finished)):continue
        event=json.loads(detail);scan=event.get('scan') or {};setups={};conditions={}
        for direction in ('LONG','SHORT'):
            setups[direction]={}
            for family,checks in (scan.get('setups') or {}).get(direction,{}).items():
                if not FAMILY.fullmatch(family) or not isinstance(checks,dict):continue
                setups[direction][family]={}
                for name,c in checks.items():
                    if not NAME.fullmatch(name) or not isinstance(c,dict):continue
                    setups[direction][family][name]={k:c[k] for k in ('value','operator','threshold','passed') if k in c and scalar(c[k])}
                    key=direction.lower()+'_'+family.removeprefix('mark_')+'_'+name
                    if len(key)<=64 and type(c.get('passed')) is bool:conditions[key]=c['passed']
        safe={'provenance':'independent_public_market_qa','scan':{'data_status':'observed' if scan.get('data_status')=='observed' else 'unavailable',
                      'matches_engine':scan.get('matches_engine') if type(scan.get('matches_engine')) is bool else None,'setups':setups}}
        clean.append((boundary,started,finished,json.dumps(safe,allow_nan=False,separators=(',',':'))))
        scans.append({'timestamp':finished,'conditions':conditions})
    fd,name=tempfile.mkstemp(prefix='.qa-',suffix='.sqlite',dir=SNAPSHOT.parent);os.close(fd)
    try:
        with sqlite3.connect(name) as dst:
            dst.execute('CREATE TABLE scans(boundary INTEGER,started REAL,finished REAL,detail TEXT)')
            dst.executemany('INSERT INTO scans VALUES(?,?,?,?)',clean);dst.commit()
            assert dst.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        os.chmod(name,0o640)
        with open(name,'rb') as f:os.fsync(f.fileno())
        os.replace(name,SNAPSHOT)
    finally:
        if os.path.exists(name):os.unlink(name)
    atomic_json(REPORT,{'schema_version':1,'source_kind':'independent_public_market_qa','generated_at':time.time(),'source_latest_finished':max((r[2] for r in clean),default=None),'scans':scans})
    for parent in (REPORT.parent,SNAPSHOT.parent):
        fd=os.open(parent,os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    print('sanitized_qa_export rows='+str(len(clean))+' source_latest_finished='+str(max((r[2] for r in clean),default=None)))
if __name__=='__main__':export()
