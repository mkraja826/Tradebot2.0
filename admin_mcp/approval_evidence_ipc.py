"""Linux-only isolated evidence transport; no administrative execution."""
import json
import socket
import sqlite3
from contextlib import closing
from approval_evidence import peer_uid,receive

LIMIT=1024

def read_message(sock):
    data=bytearray()
    while len(data)<=LIMIT:
        part=sock.recv(1)
        if part==b"\n":
            return json.loads(data)
        if not part:
            break
        data.extend(part)
    raise ValueError("invalid frame")

def send_message(sock,obj):
    data=json.dumps(obj,separators=(",",":"),allow_nan=False).encode("ascii")
    if len(data)>LIMIT:
        raise ValueError("oversized frame")
    sock.sendall(data+b"\n")

def handle(sock,db,allowed_uid):
    sock.settimeout(3)
    if allowed_uid<=0 or peer_uid(sock)!=allowed_uid:
        raise PermissionError("client denied")
    obj=read_message(sock)
    if type(obj) is not dict or set(obj)!={"request_id","fingerprint","commit_sha"}:
        raise ValueError("invalid request")
    ack=receive(db,sock,allowed_uid,**obj)
    send_message(sock,{"ack":ack})

def submit(path,server_uid,request_id,fingerprint,commit_sha):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        sock.settimeout(3)
        sock.connect(path)
        if server_uid<=0 or peer_uid(sock)!=server_uid:
            raise PermissionError("server denied")
        send_message(sock,dict(request_id=request_id,fingerprint=fingerprint,commit_sha=commit_sha))
        if read_message(sock)!={"ack":request_id}:
            raise ValueError("invalid acknowledgment")
        return request_id

def serve(listener,db_path,allowed_uid):
    while True:
        conn,_=listener.accept()
        with conn:
            try:
                with closing(sqlite3.connect(db_path,timeout=3)) as db:
                    handle(conn,db,allowed_uid)
            except (OSError,ValueError,TypeError,sqlite3.Error):
                # No acknowledgment on failure; caller must stop.
                continue
