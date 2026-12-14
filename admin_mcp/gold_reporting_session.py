"""Protected reporting epoch; no order interface and no trading-journal writes.

Numbering reuses PR #154's unchanged gold_trade_epoch module. Initialization
requires an approved pending deployment, real held gate/operation locks and
fresh reconciled flat demo evidence. Existing epochs are never reset.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import time
import tempfile
from contextlib import closing
from gold_runtime_gate import canonical,unique,hex_value
from gold_trade_epoch import project_trade_epoch as legacy_project_trade_epoch
from gold_flat_history_reporting import project_trade_epoch
from vm_release import trusted

def sha(raw):return hashlib.sha256(raw).hexdigest()

def reporting_origin(policy):
    """A chained amendment retains the original authenticated reporting epoch."""
    from gold_release_registry import (validate_policy,FLAT_HISTORY_REVIEW_POLICY,COMBINED_REVIEW_POLICY,
        ADAPTIVE_SL_REVIEW_POLICY,ACTIVE_V22_REVIEW_POLICY,SIX_STRATEGY_REVIEW_POLICY,
        VOLATILITY_ADVISORY_REVIEW_POLICY,v22_review_policy)
    p=validate_policy(policy,policy['commit'],policy['manifest_sha256'])
    if p.get('version')==4:
        p=VOLATILITY_ADVISORY_REVIEW_POLICY
    if p==VOLATILITY_ADVISORY_REVIEW_POLICY:
        if (p['base_composite_commit'],p['base_manifest_sha256'])!=(SIX_STRATEGY_REVIEW_POLICY['commit'],SIX_STRATEGY_REVIEW_POLICY['manifest_sha256']):
            raise PermissionError('volatility advisory reporting ancestry mismatch')
        p=SIX_STRATEGY_REVIEW_POLICY
    if p==SIX_STRATEGY_REVIEW_POLICY:
        if (p['base_composite_commit'],p['base_manifest_sha256'])!=(ADAPTIVE_SL_REVIEW_POLICY['commit'],ADAPTIVE_SL_REVIEW_POLICY['manifest_sha256']):
            raise PermissionError('six strategy reporting ancestry mismatch')
        p=ADAPTIVE_SL_REVIEW_POLICY
    if p==ADAPTIVE_SL_REVIEW_POLICY:
        if (p['base_composite_commit'],p['base_manifest_sha256'])!=(ACTIVE_V22_REVIEW_POLICY['commit'],ACTIVE_V22_REVIEW_POLICY['manifest_sha256']):
            raise PermissionError('adaptive SL reporting ancestry mismatch')
        p=ACTIVE_V22_REVIEW_POLICY
    if v22_review_policy(p):
        if (p['base_composite_commit'],p['base_manifest_sha256'])!=(FLAT_HISTORY_REVIEW_POLICY['commit'],FLAT_HISTORY_REVIEW_POLICY['manifest_sha256']):
            raise PermissionError('V2.2 reporting ancestry mismatch')
        p=FLAT_HISTORY_REVIEW_POLICY
    if p==FLAT_HISTORY_REVIEW_POLICY:
        if (p['base_composite_commit'],p['base_manifest_sha256'])!=(COMBINED_REVIEW_POLICY['commit'],COMBINED_REVIEW_POLICY['manifest_sha256']):
            raise PermissionError('reporting ancestry mismatch')
        p=COMBINED_REVIEW_POLICY
    return (hex_value(p['base_composite_commit'],40),hex_value(p['base_manifest_sha256'],64))


class ReportingSession:
    def __init__(self,runtime,probe,*,ledger=None,trust=trusted,clock=time.time,amendment_policy=None):
        self.runtime=runtime;self.gate=runtime.gate;self.account=runtime.account;self.owner=runtime.owner
        self.source=Path(runtime.source);self.probe=probe;self.trust=trust;self.clock=clock
        self.ledger=self.gate.root/'receipts.sqlite' if ledger is None else Path(ledger)
        self.path=self.gate.root/'reporting-session.json'
        self.origin=(self.gate.commit,self.gate.manifest)
        self.amendment=amendment_policy is not None
        if self.amendment:
            from gold_release_registry import validate_policy
            policy=validate_policy(amendment_policy,self.gate.commit,self.gate.manifest)
            if policy['version'] not in (3,4):raise PermissionError('amendment policy required')
            self.origin=reporting_origin(policy)

    def claim(self,rid,fp,state,*,created=None,pending=False,origin=False):
        from gold_control_client import binding
        for value in (rid,fp,state):hex_value(value,64)
        if origin and pending:raise PermissionError('historical claim cannot authorize initialization')
        commit,manifest=self.origin if origin else (self.gate.commit,self.gate.manifest)
        request=dict(binding('gold_release_deploy',commit,manifest),method='execute',
                     request_id=rid,fingerprint=fp,state_digest=state)
        path=self.trust(self.ledger)
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            db.execute('PRAGMA query_only=ON')
            row=db.execute('SELECT fingerprint,action,binding,claimed_at,result FROM gold_control_claims WHERE request_id=?',(rid,)).fetchone()
        if (not row or row[0]!=fp or row[1]!='gold_release_deploy' or row[2]!=sha(canonical(request))
                or type(row[3]) is not int):raise PermissionError('exact deployment claim unavailable')
        at=int(self.clock()) if created is None else created
        if type(at) is not int or not row[3]<=at<=row[3]+600:raise PermissionError('deployment claim age invalid')
        if pending and row[4] is not None:raise PermissionError('fresh pending deployment required')
        if origin and self.amendment and row[4] is None:
            raise PermissionError('completed historical deployment required')
        if row[4] is not None:
            result=json.loads(row[4],object_pairs_hook=unique)
            wanted=dict(request_id=rid,fingerprint=fp,commit_sha=commit,manifest_sha256=manifest,
                        action='gold_release_deploy',status='succeeded',execution_effect='release_switch_verified',postcondition_verified=True)
            if type(result) is not dict or any(type(result.get(k)) is not type(v) or result[k]!=v for k,v in wanted.items()):
                raise PermissionError('deployment receipt scope mismatch')

    def rows(self):
        path=self.source/'episodes.sqlite';info=path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=self.owner or info.st_nlink!=1 or info.st_mode&0o022):
            raise PermissionError('owned episode journal required')
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            if db.execute('SELECT account_id FROM gold_v2_runtime_owner WHERE singleton=1').fetchall()!=[(self.account,)]:
                raise PermissionError('reporting account ownership mismatch')
            columns={row[1] for row in db.execute('PRAGMA table_info(gold_v2_episode_observations)')}
            # Older reporting journals have no evidence column. Such a row
            # cannot prove a flat-history warning; keep it unresolved.
            evidence_sql=("CASE WHEN json_extract(o.result,'$.status')='flat_attribution_unverified' "
                          "THEN o.evidence ELSE NULL END" if 'evidence' in columns else 'NULL')
            rows=db.execute('''SELECT e.client_id,e.seed,o.result, '''+evidence_sql+'''
                FROM gold_v2_episodes e LEFT JOIN gold_v2_episode_observations o
                  ON o.client_id=e.client_id AND o.observed_at=(
                    SELECT MAX(x.observed_at) FROM gold_v2_episode_observations x
                    WHERE x.client_id=e.client_id)
                LIMIT 10001''').fetchall()
        if len(rows)>10000:raise ValueError('bounded reporting history required')
        return rows

    def document(self):
        path=self.trust(self.path);info=path.lstat()
        if info.st_nlink!=1 or info.st_size>65536:raise PermissionError('bounded single-link epoch required')
        raw=path.read_bytes();doc=json.loads(raw,object_pairs_hook=unique)
        expected=dict(version=1,symbol='XAUTUSD',environment='demo',commit_sha=self.origin[0],
            manifest_sha256=self.origin[1],account_identity_sha256=sha(self.account.encode()),
            initial_numbered_trade_count=0,initial_session_pnl='0',trading_authorized=False,execution_effect='none')
        fields=set(expected)|{'created_utc','start_utc','request_id','fingerprint','state_digest',
            'checkpoint_manifest_sha256','initial_projection_sha256','initial_historical_episode_count'}
        if type(doc) is not dict or set(doc)!=fields or any(type(doc.get(k)) is not type(v) or doc[k]!=v for k,v in expected.items()):
            raise PermissionError('reporting epoch scope mismatch')
        if (type(doc['start_utc']) is not int or doc['start_utc']<=0 or doc['created_utc']!=doc['start_utc']
                or type(doc['created_utc']) is not int or doc['start_utc']>int(self.clock())
                or type(doc['initial_historical_episode_count']) is not int or doc['initial_historical_episode_count']<0):
            raise PermissionError('reporting epoch clock or history invalid')
        for field in ('checkpoint_manifest_sha256','initial_projection_sha256'):hex_value(doc[field],64)
        self.claim(doc['request_id'],doc['fingerprint'],doc['state_digest'],created=doc['created_utc'],origin=True)
        return doc,sha(raw)

    def inspect(self):
        doc,digest=self.document()
        report=dict(initialized=True,symbol='XAUTUSD',environment='demo',commit_sha=self.gate.commit,
            manifest_sha256=self.gate.manifest,account_identity_sha256=doc['account_identity_sha256'],
            reporting_digest=digest,trading_authorized=False,execution_effect='none')
        if self.amendment:
            report.update(epoch_origin_commit=self.origin[0],epoch_origin_manifest=self.origin[1],
                          reporting_start_utc=doc['start_utc'],epoch_preserved=True)
        return report

    def initialize(self,*,request_id,fingerprint,state_digest,checkpoint_manifest_sha256):
        if self.amendment:
            raise PermissionError('amendments must preserve the existing reporting epoch')
        from gold_control_backend import flock_writers
        from gold_maintenance_boundary import flat_evidence
        self.claim(request_id,fingerprint,state_digest,pending=True)
        hex_value(checkpoint_manifest_sha256,64)
        self.gate.trust_root(self.gate.root)
        fd=self.gate._open('operation.lock')
        try:
            if flock_writers(os.fstat(fd))!=[str(os.getpid())]:raise PermissionError('held deployment operation required')
        finally:os.close(fd)
        actor=self.runtime.inspect_locked()
        if actor['gate']['paused'] is not True:raise PermissionError('exclusive paused runtime required')
        evidence=self.probe()
        if (not flat_evidence(evidence,self.clock) or evidence['outstanding_episodes']!=0
                or evidence.get('journal_reconciliation_verified') is not True
                or evidence.get('account_identity_sha256')!=sha(self.account.encode())):
            raise PermissionError('fresh reconciled flat account required')
        after=self.runtime.inspect_locked()
        if any(after[k]!=actor[k] for k in ('process_id','process_start_ticks','gate')):
            raise PermissionError('runtime changed during reporting preflight')
        if os.path.lexists(self.path):return self.inspect()
        start=int(self.clock());projection=legacy_project_trade_epoch(
            [row[:3] for row in self.rows()],start_utc=start,account_id=self.account)
        if (projection['historical_unresolved_count'] or projection['episodes'] or projection['numbered_trade_count']
                or projection['current_unresolved_outcome_count'] or projection['numbering_complete'] is not True):
            raise PermissionError('empty reconciled reporting cutoff required')
        doc=dict(version=1,symbol='XAUTUSD',environment='demo',commit_sha=self.gate.commit,manifest_sha256=self.gate.manifest,
            account_identity_sha256=sha(self.account.encode()),created_utc=start,start_utc=start,request_id=request_id,
            fingerprint=fingerprint,state_digest=state_digest,checkpoint_manifest_sha256=checkpoint_manifest_sha256,
            initial_projection_sha256=sha(canonical(projection)),initial_historical_episode_count=projection['historical_episode_count'],
            initial_numbered_trade_count=0,initial_session_pnl='0',trading_authorized=False,execution_effect='none')
        raw=canonical(doc);fd,name=tempfile.mkstemp(prefix='.reporting-',dir=self.gate.root)
        try:
            with os.fdopen(fd,'wb') as stream:
                stream.write(raw);stream.flush();os.fsync(stream.fileno())
            # Atomic non-overwriting publication. The temporary hard link is
            # removed before inspection; the retained file is single-link.
            os.link(name,self.path)
        finally:
            if os.path.exists(name):os.unlink(name)
        directory=os.open(self.gate.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(directory)
        finally:os.close(directory)
        return self.inspect()

    def projection(self):
        doc,digest=self.document()
        result=project_trade_epoch(self.rows(),start_utc=doc['start_utc'],account_id=self.account)
        ready=result['numbering_complete'] and result['historical_unresolved_count']==0
        empty=(result['numbered_trade_count']==0 and not result['episodes'] and ready and result['current_unresolved_outcome_count']==0)
        return dict(result,reporting_digest=digest,next_trade_number=result['numbered_trade_count']+1 if ready else None,
            session_pnl='0' if empty else None,
            pnl_basis=('verified_empty_session' if empty else
                       'attribution_warning_unverified' if result.get('current_attribution_warning_count')
                       else 'use_existing_trade_accounting'))
