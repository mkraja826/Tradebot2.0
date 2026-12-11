"""Fixed Unix socket client with kernel-supplied reply identity verification."""
import json
import socket
import struct


def call(path,uid,method,**fields):
    # A verified full-size checkpoint may consume its entire 240-second
    # copy budget, plus independent preflight and postcondition observations.
    # Only the existing long-running Gold operations receive this reply budget.
    timeout=600 if method=='execute' and fields.get('operation') in ('gold_checkpoint','gold_release_deploy','gold_release_rollback') else 240
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(timeout);channel.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
        channel.connect(path)
        raw_request=json.dumps(dict(method=method,**fields),sort_keys=True,separators=(',',':'),allow_nan=False).encode()
        if len(raw_request)>131072:raise ValueError('oversized executor request')
        channel.sendall(raw_request+b'\n');channel.settimeout(timeout)
        raw=bytearray()
        while b'\n' not in raw:
            data,ancillary,flags,_=channel.recvmsg(8193-len(raw),socket.CMSG_SPACE(struct.calcsize('3i')))
            if not data or flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC):raise PermissionError('incomplete executor response')
            identities=[struct.unpack('3i',value) for level,kind,value in ancillary if level==socket.SOL_SOCKET and kind==socket.SCM_CREDENTIALS]
            if len(identities)!=1 or identities[0][1]!=uid:raise PermissionError('wrong executor response identity')
            raw.extend(data)
            if len(raw)>8192:raise ValueError('oversized executor response')
        response=json.loads(raw)
    if 'result' not in response:raise RuntimeError('administrative executor denied or unconfirmed')
    return response['result']
