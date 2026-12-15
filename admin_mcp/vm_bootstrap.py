"""Local first-install client; uses the existing authenticated control socket.

Run as tb2-admin after independently provisioning the approval gateway and an
operator credential. This client cannot enroll credentials or grant approvals.
"""
import argparse
import json
import socket

CONTROL = "/run/recover-admin-v2-control.sock"


def call(method, *args):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(30)
        sock.connect(CONTROL)
        sock.sendall(json.dumps([method, args]).encode() + b"\n")
        with sock.makefile("rb") as stream:
            reply = json.loads(stream.readline(8193))
    if "result" not in reply:
        raise RuntimeError(reply.get("error", "release control unavailable"))
    return reply["result"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("request").add_argument("commit_sha")
    execute = commands.add_parser("execute")
    execute.add_argument("request_id")
    execute.add_argument("fingerprint")
    commands.add_parser("status").add_argument("commit_sha")
    args = parser.parse_args()
    if args.operation == "request":
        result = call("request", "initialize_admin", args.commit_sha, None)
    elif args.operation == "execute":
        result = call("execute", args.request_id, args.fingerprint, "initialize_admin")
    else:
        result = call("status", args.commit_sha)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
