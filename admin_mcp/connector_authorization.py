"""Owner-selected noninteractive authorization, separate from authentication.

Only trusted startup code loads this root-owned policy. MCP arguments and
environment variables cannot select this mode. No passkey records are fabricated.
"""
from pathlib import Path
import json
import time

POLICY=Path('/etc/recover-admin-v2/connector-authorization.json')
FIELD='_trusted_connector_authorization'
ACTIONS={'admin_operation','initialize_admin','upgrade_admin','rollback_version','rollback_bootstrap'}


def validate(grant,operator,now=None):
    now=int(time.time()) if now is None else now
    if (type(grant) is not dict or set(grant)!={'version','mode','operator','actions','not_before','machine_id','transport_evidence_sha256'}
            or type(grant['version']) is not int or grant['version']!=1
            or grant['mode']!='authenticated_connector' or grant['operator']!=operator
            or type(grant['actions']) is not list or not grant['actions']
            or any(type(a) is not str or a not in ACTIONS for a in grant['actions'])
            or len(set(grant['actions']))!=len(grant['actions'])
            or type(grant['not_before']) is not int or not 0<=grant['not_before']<=now
            or type(grant['machine_id']) is not str or not grant['machine_id']
            or type(grant['transport_evidence_sha256']) is not str):
        raise PermissionError('invalid authenticated connector authorization')
    import re
    if not re.fullmatch('[0-9a-f]{64}',grant['transport_evidence_sha256']):
        raise PermissionError('verified transport evidence required')
    return dict(grant)


def load(operator,path=POLICY):
    from vm_release import trusted
    try:path.lstat()
    except FileNotFoundError:return None
    raw=trusted(path).read_bytes()
    if len(raw)>8192:raise ValueError('bounded authorization policy required')
    grant=validate(json.loads(raw),operator)
    if grant['machine_id']!=Path('/etc/machine-id').read_text().strip():
        raise PermissionError('connector authorization belongs to another host')
    return grant


def configured_policy(policy,operator):
    # Never accept an embedded grant from a configuration file or MCP caller.
    result={key:value for key,value in policy.items() if key!=FIELD}
    grant=load(operator)
    if grant is not None:result[FIELD]=grant
    return result


def connector_authorized(policy,operator,intent):
    if FIELD not in policy:return False
    grant=validate(policy[FIELD],operator)
    if (operator not in policy['operators'] or intent.get('operator')!=operator
            or intent.get('action') not in grant['actions']
            or intent['action'] not in policy['allowed_actions']
            or type(intent.get('created')) is not int or intent['created']<grant['not_before']):
        raise PermissionError('authenticated connector scope denied')
    # Intent integrity, exact arguments, expiry and one-shot claims remain the
    # responsibility of the existing controller boundaries.
    return True


def require_authorization(db,policy,operator,intent,fingerprint):
    if connector_authorized(policy,operator,intent):return 'authenticated_connector'
    row=db.execute('SELECT a.approved_at FROM recorded_approvals a '
        'JOIN credentials c ON c.id=a.credential_id AND c.operator=a.operator '
        'WHERE a.request_id=? AND a.operator=? AND a.fingerprint=?',
        (intent['request_id'],operator,fingerprint)).fetchone()
    if not row or not intent['created']<=row[0]<=int(time.time())<intent['expires']:
        raise PermissionError('passkey approval unavailable')
    return 'passkey'
