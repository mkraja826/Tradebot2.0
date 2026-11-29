"""Verify and execute an isolated signed application entrypoint."""
import json
import os
import re
import sys
from pathlib import Path
from http.server import HTTPServer,BaseHTTPRequestHandler
from approval_release_startup import read_config
from approval_activation_guard import protected_read
from approval_activation_reconcile import reconcile

def serve(root,port,*,execute=False):
    root=Path(root)
    if not re.fullmatch(r"/tmp/[A-Za-z0-9_-]+",str(root)) or root.resolve()!=root or not (root/"ISOLATED_TEST_ONLY").is_file():
        raise ValueError("isolated root required")
    if type(port) is not int or not 1<=port<=65535: raise ValueError("invalid port")
    link=os.readlink(root/"active")
    if not re.fullmatch(r"releases/[0-9a-f]{40}",link): raise ValueError("invalid active release")
    commit=link.split("/")[1]
    metadata=root/"metadata"/commit
    if metadata.resolve()!=metadata: raise ValueError("invalid metadata")
    manifest=json.loads(protected_read(metadata,"manifest.json",limit=65536))
    sig=protected_read(metadata,"manifest.sig")
    key=protected_read(root,"release.pub")
    if reconcile(root,commit,manifest,sig,key)!="verified_active": raise RuntimeError("unverified release")
    if execute:
        if "service.py" not in manifest["files"]:
            raise ValueError("signed application entrypoint required")
        release=root/"releases"/commit
        os.chdir(release)
        os.execve(sys.executable,[sys.executable,"-I",str(release/"service.py")],{"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","RECOVER_ISOLATED":"1","RECOVER_COMMIT":commit,"RECOVER_HEALTH_PORT":str(port)})
    class Health(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path!="/health":
                self.send_error(404)
                return
            body=json.dumps({"status":"ok","commit":commit}).encode()
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    with HTTPServer(("127.0.0.1",port),Health) as server:
        server.serve_forever()

if __name__=="__main__":
    config=read_config(sys.argv[1])
    serve(config["root"],config["health_port"],execute=True)
