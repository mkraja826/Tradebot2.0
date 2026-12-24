"""Gold demo entry admission primitive; no broker or service access.

The runtime must use entry_window around its complete entry dispatch path.
Existing-position management must not acquire this gate. A protected root
policy and stable lock inode must be provisioned before an integrated runtime
is launched. Missing or malformed state denies new entries.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from contextlib import contextmanager
import tempfile

ROOT=Path("/var/lib/recover-gold-control")

def hex_value(value,size):
    if type(value) is not str or not re.fullmatch("[0-9a-f]{"+str(size)+"}",value):
        raise ValueError("invalid digest")
    return value

def protected_root(root):
    for p in (*reversed(root.parents),root):
        s=p.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:
            raise PermissionError("untrusted gate directory")

def canonical(data):
    return json.dumps(data,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def digest(data):
    return hashlib.sha256(canonical(data)).hexdigest()

def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError("duplicate gate field")
        d[k]=v
    return d

class EntryGate:
    def __init__(self,commit_sha,manifest_sha256,*,root=ROOT,trust_root=protected_root,owner=0):
        self.commit=hex_value(commit_sha,40);self.manifest=hex_value(manifest_sha256,64)
        self.root=Path(root);self.trust_root=trust_root;self.owner=owner

    def _open(self,name):
        fd=os.open(self.root/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        try:
            s=os.fstat(fd)
            if not stat.S_ISREG(s.st_mode) or s.st_uid!=self.owner or s.st_mode&0o022 or s.st_nlink!=1:
                raise PermissionError("untrusted gate file")
        except BaseException:
            os.close(fd);raise
        return fd

    @contextmanager
    def _locked(self,mode):
        self.trust_root(self.root)
        fd=self._open("entry.lock")
        try:
            fcntl.flock(fd,mode|fcntl.LOCK_NB)
            yield
        finally:os.close(fd)

    def _read(self):
        with os.fdopen(self._open("entry.json"),"rb") as f:raw=f.read(4097)
        if len(raw)>4096:raise ValueError("oversized gate policy")
        p=json.loads(raw,object_pairs_hook=unique)
        fields={"version","symbol","environment","commit_sha","manifest_sha256","generation","paused"}
        if type(p) is not dict or set(p)!=fields:raise ValueError("invalid gate schema")
        if (type(p["version"]) is not int or p["version"]!=1 or p["symbol"]!="XAUTUSD"
            or p["environment"]!="demo" or p["commit_sha"]!=self.commit or p["manifest_sha256"]!=self.manifest
            or type(p["generation"]) is not int or not 0<=p["generation"]<2**63-1
            or type(p["paused"]) is not bool):
            raise ValueError("wrong gate scope or state")
        return p

    def observe(self):
        with self._locked(fcntl.LOCK_SH):
            p=self._read()
            return {"paused":p["paused"],"generation":p["generation"],"state_digest":digest(p)}

    @contextmanager
    def entry_window(self):
        # Hold the shared lock through the whole entry operation, not just a
        # check before network dispatch. Pause may claim only an idle window.
        try:
            self.trust_root(self.root)
            fd=self._open("entry.lock")
        except (OSError,ValueError,TypeError):
            yield False;return
        try:
            try:
                fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
                allowed=not self._read()["paused"]
            except (OSError,ValueError,TypeError,KeyError):
                allowed=False
            yield allowed
        finally:os.close(fd)

    def pause(self,expected_state_digest):
        """Root-side CAS for an already integrated runtime. No resume primitive."""
        hex_value(expected_state_digest,64)
        if os.geteuid()!=self.owner:raise PermissionError("wrong gate writer")
        with self._locked(fcntl.LOCK_EX):
            p=self._read()
            if digest(p)!=expected_state_digest:raise PermissionError("gate state changed")
            if p["paused"]:return dict(paused=True,generation=p["generation"],state_digest=digest(p),changed=False)
            p=dict(p,paused=True,generation=p["generation"]+1)
            fd,name=tempfile.mkstemp(prefix=".entry-",dir=self.root)
            try:
                with os.fdopen(fd,"wb") as f:
                    f.write(canonical(p));os.fchmod(f.fileno(),0o644);f.flush();os.fsync(f.fileno())
                os.replace(name,self.root/"entry.json")
                dfd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
                try:os.fsync(dfd)
                finally:os.close(dfd)
            finally:
                if os.path.exists(name):os.unlink(name)
            verified=self._read()
            if verified!=p:raise RuntimeError("gate postcondition unverified")
            return dict(paused=True,generation=p["generation"],state_digest=digest(p),changed=True)

def gated_entry(gate,entry,paused_result):
    """Adapter for the entry-only branch; management stays outside this call."""
    with gate.entry_window() as allowed:
        return entry() if allowed else paused_result()
