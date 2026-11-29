import os
import pwd
import socket
from approval_evidence_ipc import serve

def main():
    if os.environ.get("LISTEN_PID")!=str(os.getpid()) or os.environ.get("LISTEN_FDS")!="1":
        raise RuntimeError("socket activation required")
    uid=pwd.getpwnam("recover-approval").pw_uid
    with socket.socket(fileno=3) as listener:
        if listener.family!=socket.AF_UNIX or listener.getsockname()!="/run/recover-evidence.sock":
            raise RuntimeError("unexpected socket")
        serve(listener,"/var/lib/recover-evidence/evidence.sqlite",uid)

if __name__=="__main__":
    main()
