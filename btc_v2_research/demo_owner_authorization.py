"""Root-provisioned owner authorization without a WebAuthn prompt.

This adds no HTTP execution endpoint. The owner policy must be provisioned only
through the authenticated administration channel after commissioning succeeds.
"""
from pathlib import Path
import hashlib
import re

POLICY_PATH=Path('/etc/recover-btc-v3/owner-authorization.json')


def validate(policy,request,*,revision,account,now,machine_id):
    from btc_v2_research.demo_activation import POLICY,validate_request
    expected={'version','mode','enabled','operator','revision','account_sha256',
              'identity_binding_sha256','policy','not_before','machine_id','transport_evidence_sha256'}
    validate_request(request,revision=revision,account=account,now=now)
    if (type(policy) is not dict or set(policy)!=expected or type(policy['version']) is not int or policy['version']!=1
            or policy['mode']!='authenticated_owner' or policy['enabled'] is not True
            or type(policy['operator']) is not str or not 1<=len(policy['operator'])<=128
            or policy['revision']!=revision or policy['account_sha256']!=hashlib.sha256(str(account).encode()).hexdigest()
            or policy['policy']!=POLICY or policy['identity_binding_sha256'] is None
            or policy['identity_binding_sha256']!=request['identity_binding_sha256']
            or policy['machine_id']!=machine_id or not machine_id
            or type(policy['not_before']) is not int or not 0<=policy['not_before']<=request['issued_at']<=now
            or not isinstance(policy['transport_evidence_sha256'],str)
            or not re.fullmatch('[0-9a-f]{64}',policy['transport_evidence_sha256'])):
        raise PermissionError('owner_execution_scope_denied')


def approved(grant,*,revision,account,now,read_document,machine_id):
    from btc_v2_research.demo_activation import digest
    if set(grant)!={'version','authorization','request','request_sha256','operator','authorized_at','policy_sha256'}:
        return False
    policy=read_document(POLICY_PATH)
    request=grant['request']
    validate(policy,request,revision=revision,account=account,now=now,machine_id=machine_id)
    return (type(grant['version']) is int and grant['version']==1 and grant['authorization']=='authenticated_owner'
            and grant['operator']==policy['operator'] and grant['request_sha256']==digest(request)
            and grant['policy_sha256']==digest(policy) and type(grant['authorized_at']) is int
            and request['issued_at']<=grant['authorized_at']<=now
            and grant['authorized_at']<request['approval_expires_at'])
