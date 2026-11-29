"""Receiver primitive for a separate trusted evidence service; no real execution."""
import socket
import struct
import sqlite3
import re

def peer_uid(connection):
    return struct.unpack("3i",connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))[1]

def record(db,uid,allowed_uid,request_id,fingerprint,commit_sha):
    if type(uid) is not int or uid<=0 or uid!=allowed_uid:
        raise PermissionError("peer denied")
    for value,size in ((request_id,64),(fingerprint,64),(commit_sha,40)):
        if not isinstance(value,str) or not re.fullmatch("[0-9a-f]{%d}"%size,value):
            raise ValueError("invalid evidence")
    if db.in_transaction:
        raise ValueError("dedicated transaction required")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE IF NOT EXISTS evidence (request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, commit_sha TEXT NOT NULL)")
    with db:
        db.execute("INSERT INTO evidence VALUES (?,?,?)",(request_id,fingerprint,commit_sha))
    return request_id

def receive(db,connection,allowed_uid,request_id,fingerprint,commit_sha):
    return record(db,peer_uid(connection),allowed_uid,request_id,fingerprint,commit_sha)
