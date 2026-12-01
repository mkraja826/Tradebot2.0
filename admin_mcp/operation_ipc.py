"""Fixed Unix socket client with kernel-supplied reply identity verification."""
import json
import socket
import struct


def call(path,uid,method,**fields):
    from approval_rollback_ipc import send
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(240);channel.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
        channel.connect(path);send(channel,dict(method=method,**fields),131072);channel.settimeout(240)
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
