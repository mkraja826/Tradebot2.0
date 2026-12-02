"""Typed independent bootstrap rollback authorization; never executes code.

The existing protected signer owns the private key and claim ledger. This new
action is disabled unless explicitly enabled in both trusted owner and signer
policies. No caller-supplied authorization mode or passkey record is accepted.
"""
import re
import secrets
import time
if __name__=='__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parent))

ACTION='rollback_bootstrap'
ENV='recover-admin-bootstrap'
ROOT='/opt/recover-admin-v2'
DOMAIN=b'recover-admin-bootstrap-rollback-v1\0'


def parameters(value):
    if (type(value) is not dict or set(value)!=
            {'root','from_commit','commit_sha','from_manifest_sha256','to_manifest_sha256','target'} or
            value['root']!=ROOT or value['from_commit']==value['commit_sha'] or
            any(type(value[k]) is not str or not re.fullmatch('[0-9a-f]{40}',value[k])
                for k in ('from_commit','commit_sha')) or
            any(type(value[k]) is not str or not re.fullmatch('[0-9a-f]{64}',value[k])
                for k in ('from_manifest_sha256','to_manifest_sha256'))):
        raise ValueError('invalid bootstrap rollback revisions')
    target=value['target']
    if (type(target) is not dict or set(target)!={'project','zone','instance','instance_id'} or
            any(type(v) is not str or not re.fullmatch('[A-Za-z0-9_-]{1,128}',v) for v in target.values())):
        raise ValueError('exact bootstrap rollback VM required')
    return value


def check_intent(intent):
    if (intent.get('version')!=2 or intent.get('repository')!='mkraja826/Tradebot2.0' or
            intent.get('environment')!=ENV or intent.get('mode')!='rollback' or intent.get('action')!=ACTION):
        raise ValueError('wrong bootstrap rollback environment')
    parameters(intent.get('parameters'))


def issue(db,policy,operator,request_id,fingerprint,private_key):
    import approval_intent
    from approval_audit_chain import canonical
    from connector_authorization import connector_authorized
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if db.in_transaction:raise ValueError('dedicated connection required')
    db.execute('BEGIN IMMEDIATE')
    try:
        intent,actual=approval_intent.load(db,request_id,operator)
        check_intent(intent)
        if (operator not in policy['operators'] or ACTION not in policy['allowed_actions'] or
                not secrets.compare_digest(actual,fingerprint) or not connector_authorized(policy,operator,intent)):
            raise PermissionError('independent bootstrap rollback scope denied')
        if db.execute('SELECT 1 FROM execution_claims WHERE request_id=?',(request_id,)).fetchone():
            raise PermissionError('bootstrap rollback already claimed')
        p=intent['parameters']
        auth=dict(root=p['root'],target=p['target'],**{'from':p['from_commit'],'to':p['commit_sha']},
                  from_manifest_sha256=p['from_manifest_sha256'],to_manifest_sha256=p['to_manifest_sha256'],
                  nonce=request_id,created=intent['created'],expires=intent['expires'])
        validate=getattr(db,'validate_filesystem',lambda:None);validate()
        now=int(time.time())
        db.execute('INSERT INTO execution_claims VALUES (?,?,?,?,?)',
                   (request_id,fingerprint,operator,p['commit_sha'],now))
        db.execute('INSERT INTO execution_audit(request_id,event,at) VALUES (?,?,?)',(request_id,'claimed',now))
        db.commit();validate()
        # Failure after claim never restores authority or allows a retry.
        signature=Ed25519PrivateKey.from_private_bytes(private_key).sign(DOMAIN+canonical(auth))
        validate()
        return auth,signature
    except BaseException:
        db.rollback()
        raise


def offline_issue(operator,scope,*,state=None,config=None):
    """Trusted signer-side maintenance path; no new socket or service restart.

    Production main supplies fixed paths. Explicit fixture paths are available
    only to trusted Python callers, never through this utility's CLI.
    """
    import json
    import os
    import pwd
    from pathlib import Path
    import approval_intent
    from approval_rollback_service import protected,protected_read,protected_database,check_sidecars
    from connector_authorization import configured_policy,connector_authorized
    uid=pwd.getpwnam('recover-rollback').pw_uid
    if uid<=0 or os.geteuid()!=uid:raise PermissionError('independent signer identity required')
    parameters(scope)
    state=Path('/var/lib/recover-rollback') if state is None else Path(state)
    config=Path('/etc/recover-rollback') if config is None else Path(config)
    protected(config,0,0o755,True);protected(config/'policy.json',0,0o644)
    protected(state,uid,0o700,True);check_sidecars(state,uid)
    policy=configured_policy(json.loads(protected_read(config/'policy.json',0,0o644,65536)),operator)
    if not connector_authorized(policy,operator,dict(operator=operator,action=ACTION,created=int(time.time()))):
        raise PermissionError('explicit bootstrap owner authorization required')
    key=protected_read(state/'signing.key',uid,0o600,32)
    if len(key)!=32:raise ValueError('invalid independent signing key')
    with protected_database(state,uid) as db:
        # Existing provisioned schema only; never initialize/migrate production.
        rid,fp=approval_intent.create(db,policy,operator,ACTION,scope)
        auth,sig=issue(db,policy,operator,rid,fp,key)
    return dict(authorization=auth,signature=sig.hex())


def main():
    import argparse
    import json
    import sys
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--operator',required=True)
    args=parser.parse_args();raw=sys.stdin.buffer.read(8193)
    if len(raw)>8192:raise ValueError('bounded public bootstrap scope required')
    print(json.dumps(offline_issue(args.operator,json.loads(raw)),sort_keys=True))


if __name__=='__main__':main()
