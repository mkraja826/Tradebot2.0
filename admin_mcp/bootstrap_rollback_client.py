"""Public authorization client, invoked under the existing approval UID only."""
import json
import os
import pwd
import sys
if __name__=='__main__':
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parent))

from approval_rollback_ipc import protected_call
from bootstrap_rollback import parameters

SOCKET='/run/recover-rollback/signer.sock'


def request(operator,scope,call=protected_call):
    parameters(scope)
    client=pwd.getpwnam('recover-approval').pw_uid
    server=pwd.getpwnam('recover-rollback').pw_uid
    if client<=0 or server<=0 or client==server or os.geteuid()!=client:
        raise PermissionError('dedicated approval client identity required')
    # protected_call independently verifies the server's SO_PEERCRED UID.
    result=call(SOCKET,server,dict(op='bootstrap_request',operator=operator,parameters=scope))
    if type(result) is not dict or set(result)!={'request_id','fingerprint'}:
        raise ValueError('unconfirmed bootstrap intent')
    import re
    if any(type(v) is not str or not re.fullmatch('[0-9a-f]{64}',v) for v in result.values()):
        raise ValueError('invalid bootstrap intent binding')
    response=call(SOCKET,server,dict(op='bootstrap_issue',operator=operator,**result))
    if type(response) is not dict or set(response)!={'authorization','signature'}:
        raise ValueError('unconfirmed independent authorization')
    auth=response['authorization']
    if (type(auth) is not dict or auth.get('nonce')!=result['request_id'] or
            any(auth.get(a)!=scope[b] for a,b in
                (('root','root'),('from','from_commit'),('to','commit_sha'),('target','target'),
                 ('from_manifest_sha256','from_manifest_sha256'),('to_manifest_sha256','to_manifest_sha256')))):
        raise PermissionError('independent authorization scope mismatch')
    # This is public signed evidence; the root consumer verifies the signature
    # against its existing trusted rollback public key before any exchange.
    return response


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--operator',required=True)
    args=parser.parse_args()
    raw=sys.stdin.buffer.read(8193)
    if len(raw)>8192:raise ValueError('bounded public rollback scope required')
    print(json.dumps(request(args.operator,json.loads(raw)),sort_keys=True))


if __name__=='__main__':main()
