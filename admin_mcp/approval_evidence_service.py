import os
import pwd
import grp
import socket
from approval_evidence_ipc import serve

def main():
    uid=pwd.getpwnam("recover-approval").pw_uid
    path="/run/recover-evidence/evidence.sock"
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        listener.bind(path)
        os.chown(path,-1,grp.getgrnam("recover-approval").gr_gid)
        os.chmod(path,0o660)
        listener.listen(16)
        serve(listener,"/var/lib/recover-evidence/evidence.sqlite",uid)

if __name__=="__main__":
    main()
