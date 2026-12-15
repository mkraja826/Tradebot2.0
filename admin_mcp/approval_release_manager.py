"""Trusted local handlers; no live service or arbitrary command access."""
import json
import os
import re
import http.client
import time
from pathlib import Path
import approval_intent
import approval_execution
from approval_retention_install import activate
from approval_activation_reconcile import reconcile
from approval_rollback_ipc import submit,protected_call
from approval_activation_guard import protected_read

class ReleaseManager:
    def __init__(self,root,policy,operator,connect,release_provider,health_port,rollback_peer=None,rollback_connect=None,restart=None):
        self.root=Path(root)
        if not re.fullmatch(r"/tmp/[A-Za-z0-9_-]+",str(self.root)) or self.root.resolve()!=self.root or not (self.root/"ISOLATED_TEST_ONLY").is_file():
            raise ValueError("isolated target required")
        if type(health_port) is not int or not 1<=health_port<=65535: raise ValueError("invalid health port")
        self.policy,self.operator,self.connect=policy,operator,connect
        self.release_provider,self.health_port=release_provider,health_port
        self.rollback_peer,self.rollback_connect=rollback_peer,rollback_connect
        self.restart=restart

    def request(self,action,commit,source=None):
        if action not in ("activate_isolated","upgrade_isolated","rollback_version"): raise ValueError("action denied")
        p={"commit_sha":commit,"root":str(self.root)}
        if action!="activate_isolated": p["from_commit"]=source
        elif source is not None: raise ValueError("unexpected source")
        from contextlib import closing
        if action=="rollback_version" and self.rollback_connect is None:
            result=self.rollback_rpc("request",root=str(self.root),source=source,target=commit)
            rid,fp=result["request_id"],result["fingerprint"]
        else:
            with closing(self.connect() if action!="rollback_version" else self.rollback_connect()) as db:
                rid,fp=approval_intent.create(db,self.policy,self.operator,action,p)
        return {"request_id":rid,"fingerprint":fp,"approval_url":"https://tradingbot.micirql.com/admin/approve?request="+rid}

    def rollback_rpc(self,op,**fields):
        if self.rollback_peer is None: raise PermissionError("signer unavailable")
        return protected_call(*self.rollback_peer,dict(op=op,operator=self.operator,**fields))

    def health(self,commit):
        conn=http.client.HTTPConnection("127.0.0.1",self.health_port,timeout=2)
        try:
            conn.request("GET","/health")
            response=conn.getresponse()
            data=response.read(4097)
            return response.status==200 and len(data)<=4096 and json.loads(data)=={"status":"ok","commit":commit}
        finally: conn.close()

    def status(self,commit):
        if not re.fullmatch(r"[0-9a-f]{40}",commit): raise ValueError("invalid commit")
        manifest,sig,key=self.release_provider(commit)
        active=reconcile(self.root,commit,manifest,sig,key)=="verified_active"
        try: healthy=active and self.health(commit)
        except (OSError,ValueError,http.client.HTTPException): healthy=False
        return {"commit_sha":commit,"active_verified":active,"healthy":healthy,"environment":"isolated-test"}

    def execute(self,request_id,fingerprint,action):
        from contextlib import closing
        if action not in ("activate_isolated","upgrade_isolated","rollback_version"): raise ValueError("action denied")
        rollback=action=="rollback_version"
        from contextlib import nullcontext
        remote=rollback and self.rollback_connect is None
        binding=dict(request_id=request_id,fingerprint=fingerprint)
        with (nullcontext(None) if remote else closing(self.rollback_connect() if rollback else self.connect())) as db:
            if remote:
                result=self.rollback_rpc("inspect",**binding)
                intent,fp={"action":"rollback_version","parameters":result["parameters"]},result["fingerprint"]
            else:
                intent,fp=approval_intent.load(db,request_id,self.operator)
            def outcome(value):
                if remote:
                    if self.rollback_rpc("outcome",**binding,outcome=value)!={"status":"recorded"}:
                        raise RuntimeError("unconfirmed outcome")
                else: approval_execution.record_outcome(db,request_id,value)
            if fp!=fingerprint or intent["action"]!=action or intent["parameters"]["root"]!=str(self.root): raise PermissionError("scope denied")
            p=intent["parameters"]
            commit=p["commit_sha"]
            manifest,sig,key=self.release_provider(commit)
            claimed=False
            def claim():
                nonlocal claimed
                approval_execution.claim(db,self.policy,self.operator,request_id,fp,commit,activation_root=str(self.root),source=p.get("from_commit"))
                claimed=True
            try:
                if rollback:
                    if self.rollback_peer is None: raise PermissionError("signer unavailable")
                    auth,token=submit(*self.rollback_peer,self.operator,request_id,fp,protected_read(self.root,"trusted-rollback.pub"),str(self.root),p["from_commit"],commit,protected=True)
                    claimed=True
                    activate(self.root,commit,manifest,signature=sig,public_key=key,rollback_from=p["from_commit"],authorization=auth,authorization_signature=token)
                elif action=="upgrade_isolated":
                    activate(self.root,commit,manifest,signature=sig,public_key=key,upgrade_claim=(p["from_commit"],claim))
                else:
                    claim()
                    activate(self.root,commit,manifest,signature=sig,public_key=key)
                if reconcile(self.root,commit,manifest,sig,key)!="verified_active":
                    raise RuntimeError("active release unconfirmed")
                if self.restart is not None: self.restart(commit)
                deadline=time.monotonic()+8
                while True:
                    try:
                        if self.health(commit): break
                    except (OSError,ValueError,http.client.HTTPException): pass
                    if self.restart is None or time.monotonic()>=deadline:
                        raise RuntimeError("release health unconfirmed")
                    time.sleep(0.2)
            except Exception:
                if claimed: outcome("unknown")
                raise
            outcome("succeeded")
            return {"request_id":request_id,"commit_sha":commit,"status":"succeeded","environment":"isolated-test"}

def handlers(manager):
    """Bind to authenticated Admin transport; operator and target are server configured."""
    return {"request_release":manager.request,"execute_release":manager.execute}
