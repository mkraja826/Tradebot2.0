"""Sanitized journal reporting for the existing dashboard; no broker interface.

Published by the existing root control daemon. The dashboard reads a bounded,
root-owned snapshot, never the private epoch, approval ledger or journals.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
import time

DIRECTORY=Path('/var/lib/recover-gold-control/reporting-snapshots')
PATH=DIRECTORY/'session.json'
EPOCH=Path('/var/lib/recover-gold-control/reporting-session.json')

def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError('duplicate reporting field')
        result[k]=v
    return result

def trusted_directory(path):
    for entry in (*reversed(path.parents),path):
        info=entry.lstat()
        if info.st_uid!=0 or info.st_mode&0o022 or not stat.S_ISDIR(info.st_mode):
            raise PermissionError('protected reporting directory required')

def validate(doc,now):
    fields={'version','symbol','environment','commit_sha','manifest_sha256','reporting_digest',
        'start_utc','generated','numbered_trade_count','next_trade_number','numbering_complete',
        'historical_episode_count','historical_unresolved_count','current_unresolved_outcome_count',
        'episodes','session_pnl','pnl_basis','basis','trading_authorized','execution_effect'}
    warning_fields={'historical_attribution_warning_count','current_attribution_warning_count'}
    if (type(doc) is not dict or set(doc) not in (fields,fields|warning_fields) or type(doc.get('version')) is not int or doc['version']!=1
            or doc['symbol']!='XAUTUSD' or doc['environment']!='demo' or doc['basis']!='local_journal_snapshot_only'
            or doc['trading_authorized'] is not False or doc['execution_effect']!='none'):
        raise ValueError('invalid reporting scope')
    for key,size in (('commit_sha',40),('manifest_sha256',64),('reporting_digest',64)):
        if type(doc[key]) is not str or not re.fullmatch('[0-9a-f]{'+str(size)+'}',doc[key]):raise ValueError('invalid reporting binding')
    if (type(doc['generated']) is not int or not 0<=now-doc['generated']<=90
            or type(doc['start_utc']) is not int or not 0<doc['start_utc']<=doc['generated']):
        raise ValueError('stale or invalid reporting clock')
    for key in ('numbered_trade_count','historical_episode_count','historical_unresolved_count','current_unresolved_outcome_count'):
        if type(doc[key]) is not int or not 0<=doc[key]<=10000:raise ValueError('invalid reporting count')
    if type(doc['numbering_complete']) is not bool or type(doc['episodes']) is not list or len(doc['episodes'])>10000:
        raise ValueError('bounded journal projection required')
    historical_warnings=doc.get('historical_attribution_warning_count',0)
    current_warnings=doc.get('current_attribution_warning_count',0)
    if (type(historical_warnings) is not int or type(current_warnings) is not int
            or not 0<=historical_warnings<=doc['historical_episode_count']
            or not 0<=current_warnings<=len(doc['episodes'])
            or (warning_fields.issubset(doc) and not (historical_warnings or current_warnings))):
        raise ValueError('invalid attribution warning counts')
    numbers=[];identities=set();observed_warnings=0
    for row in doc['episodes']:
        base_row={'trade_ref','anchor_utc','journal_status','trade_number'}
        if type(row) is not dict:raise ValueError('invalid reporting row')
        warning=row.get('journal_status')=='flat_attribution_unverified'
        if warning:
            if set(row)!=base_row|{'pnl_attribution_verified'} or row['pnl_attribution_verified'] is not False:
                raise ValueError('unverified warning P&L must be explicit')
            observed_warnings+=1
        elif set(row)!=base_row:raise ValueError('invalid reporting row')
        if type(row['trade_ref']) is not str or not re.fullmatch('[0-9a-f]{64}',row['trade_ref']) or row['trade_ref'] in identities:
            raise ValueError('invalid duplicate reporting identity')
        identities.add(row['trade_ref'])
        anchor=row['anchor_utc']
        if (type(anchor) not in (int,float) or (type(anchor) is float and not math.isfinite(anchor)) or not doc['start_utc']<=anchor<=doc['generated']+30
                or type(row['journal_status']) is not str or not re.fullmatch('[a-z_]{1,80}',row['journal_status'])):
            raise ValueError('invalid reporting row evidence')
        number=row['trade_number']
        if number is not None:
            if type(number) is not int or number<=0 or row['journal_status'] not in ('closed','owned_open','flat_attribution_unverified'):
                raise ValueError('filled journal evidence required for numbering')
            numbers.append(number)
    if observed_warnings!=current_warnings:raise ValueError('attribution warning count mismatch')
    count=doc['numbered_trade_count']
    if sorted(numbers)!=list(range(1,count+1)):raise ValueError('journal number sequence mismatch')
    ready=doc['numbering_complete'] and doc['historical_unresolved_count']==0
    if doc['next_trade_number']!=(count+1 if ready else None) or (doc['next_trade_number'] is not None and type(doc['next_trade_number']) is not int):
        raise ValueError('invalid next journal number')
    empty=ready and count==0 and not doc['episodes'] and doc['current_unresolved_outcome_count']==0
    if (doc['session_pnl']!=('0' if empty else None)
            or doc['pnl_basis']!=('verified_empty_session' if empty else
                                 'attribution_warning_unverified' if current_warnings else 'use_existing_trade_accounting')):
        raise ValueError('unverified P&L must remain unknown')
    return doc

def publish(session,*,now=None,directory=DIRECTORY):
    now=int(time.time()) if now is None else now
    projection=session.projection()
    doc=dict(projection,version=1,environment='demo',commit_sha=session.gate.commit,
        manifest_sha256=session.gate.manifest,generated=now)
    doc['episodes']=[dict(trade_ref=hashlib.sha256(row['client_id'].encode()).hexdigest(),
        **{k:row[k] for k in ('anchor_utc','journal_status','trade_number','pnl_attribution_verified') if k in row})
        for row in projection['episodes']]
    validate(doc,now)
    raw=json.dumps(doc,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    if len(raw)>2*1024*1024:raise ValueError('bounded public reporting snapshot required')
    trusted_directory(directory)
    fd,name=tempfile.mkstemp(prefix='.session-',dir=directory)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw);stream.flush();os.fchmod(stream.fileno(),0o644);os.fsync(stream.fileno())
        os.replace(name,directory/'session.json')
        fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:
        if os.path.exists(name):os.unlink(name)
    return doc

def read_session(*,now=None,path=PATH,epoch=EPOCH,owner=0):
    """Missing or stale state never selects an older reporting window."""
    now=time.time() if now is None else now
    if not os.path.lexists(epoch):
        return dict(status='reporting_unavailable',trading_authorized=False,execution_effect='none')
    try:
        trusted_directory(path.parent)
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if (info.st_uid!=owner or info.st_nlink!=1 or info.st_mode&0o022 or not stat.S_ISREG(info.st_mode)
                    or info.st_size>2*1024*1024):raise PermissionError('protected bounded reporting snapshot required')
            raw=stream.read(2*1024*1024+1)
        if len(raw)>2*1024*1024:raise ValueError('oversized reporting snapshot')
        return dict(status='observed',**validate(json.loads(raw,object_pairs_hook=unique),now))
    except (OSError,ValueError,TypeError,KeyError):
        return dict(status='reporting_unavailable',trading_authorized=False,execution_effect='none')
