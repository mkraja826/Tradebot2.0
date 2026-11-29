"""Prepare signed applications for the hosted installed-unit acceptance test."""
import hashlib
import os
import socket
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from approval_audit_chain import canonical
from approval_signed_release import DOMAIN
from build_release_package import build
from install_isolated_candidate import install


APPLICATION = b'''import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"commit": os.environ["RECOVER_COMMIT"],
                                     "status": "ok"}).encode())

HTTPServer(("127.0.0.1", int(os.environ["RECOVER_HEALTH_PORT"])), Health).serve_forever()
'''


def prepare(work, dest, state):
    import subprocess

    archive = work / "candidate.tar.gz"
    build(archive)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = {
        "root": str(state), "health_port": port, "operator": "alice",
        "rollback_uid": os.getuid() + 1,
        "policy": {"operators": ["alice"], "allowed_actions": ["activate_isolated"],
                   "rp_id": "localhost", "origin": "https://localhost"},
    }
    install(archive, dest, config, hashlib.sha256(archive.read_bytes()).hexdigest())
    subprocess.run([sys.executable, "-c",
                    "import sys; from provision_isolated_state import provision; provision(sys.argv[1])",
                    str(state)], cwd=dest, check=True)
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw()
    (state / "release.pub").write_bytes(public)
    (state / "trusted-release.sha256").write_text(hashlib.sha256(public).hexdigest())
    for commit in ("a" * 40, "b" * 40):
        release = state / "releases" / commit
        release.mkdir()
        (release / "service.py").write_bytes(APPLICATION)
        metadata = state / "metadata" / commit
        metadata.mkdir()
        manifest = canonical({"commit": commit, "schema": 1,
                              "files": {"service.py": hashlib.sha256(APPLICATION).hexdigest()}})
        (metadata / "manifest.json").write_bytes(manifest)
        (metadata / "manifest.sig").write_bytes(key.sign(DOMAIN + manifest))
    (state / "active").symlink_to("releases/" + "a" * 40)
    print(port)


if __name__ == "__main__":
    prepare(*(Path(arg) for arg in sys.argv[1:]))
