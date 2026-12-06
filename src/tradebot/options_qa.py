"""Fixed read-only routes for an already-sanitized Options QA snapshot.

Called only after the dashboard's existing host/access checks. No credentials,
broker imports, directory traversal, order controls or network requests.
"""
import json
import math
import os
from pathlib import Path
import stat
import time

ROOT=Path('/run/recover-options-qa')
ROUTES={'/options-readiness','/options-readiness/','/options-readiness/index.html',
        '/options-readiness/latest.json','/api/options/readiness'}
FIELDS={'mode','observed_at','monitor_observed_at','monitor_fresh','diagnostic_ready',
        'execution_enabled','autonomous_ready','account_suffix','available_usd','positions',
        'pending_orders','explicit_margin_mode','account_mapping_verified','blockers',
        'analytics','trading_controls_available','unknown_positions_automatically_adopted','report_errors'}

def bounded(path):
    fd=os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    with os.fdopen(fd,'rb') as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):raise ValueError('invalid QA file')
        data=f.read(65537)
    if len(data)>65536:raise ValueError('QA file exceeds bound')
    return data

def response(path,root=None,now=None):
    if path not in ROUTES:return None
    root=ROOT if root is None else Path(root);now=time.time() if now is None else now
    doc=json.loads(bounded(root/'latest.json'));stamp=doc.get('observed_at')
    if (doc.get('mode')!='sanitized_read_only_options_QA' or doc.get('execution_enabled') is not False
        or doc.get('autonomous_ready') is not False or type(stamp) not in (int,float)
        or not math.isfinite(stamp) or not 0<=now-stamp<=180):
        raise ValueError('QA snapshot unavailable or stale')
    if path in ('/options-readiness/latest.json','/api/options/readiness'):
        return json.dumps({k:v for k,v in doc.items() if k in FIELDS},allow_nan=False).encode(),'application/json; charset=utf-8'
    return bounded(root/'index.html'),'text/html; charset=utf-8'
