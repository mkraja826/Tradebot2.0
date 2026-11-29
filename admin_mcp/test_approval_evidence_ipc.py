import os
import socket
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from approval_evidence_ipc import handle,submit
from approval_evidence import peer_uid

class IPCTests(unittest.TestCase):
    def test_kernel_peer(self):
        a,b=socket.socketpair()
        with a,b:
            self.assertEqual(peer_uid(a),os.getuid())
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path=str(Path(d)/"socket")
            dbpath=str(Path(d)/"db")
            args=("a"*64,"b"*64,"c"*40)
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
                listener.bind(path)
                listener.listen()
                listener.settimeout(5)
                errors=[]
                def worker():
                    try:
                        conn,_=listener.accept()
                        with conn,sqlite3.connect(dbpath) as db:
                            handle(conn,db,os.getuid())
                    except Exception as exc: errors.append(exc)
                thread=threading.Thread(target=worker)
                thread.start()
                try: self.assertEqual(submit(path,os.getuid(),*args),args[0])
                finally: thread.join(6)
                self.assertFalse(errors)
                with sqlite3.connect(dbpath) as db:
                    self.assertEqual(db.execute("SELECT * FROM evidence").fetchone(),args)
    def test_wrong_client(self):
        a,b=socket.socketpair()
        with a,b,sqlite3.connect(":memory:") as db:
            with self.assertRaises(PermissionError): handle(a,db,os.getuid()+1)
