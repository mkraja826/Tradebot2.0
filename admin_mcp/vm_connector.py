"""Signed Admin connector payload. systemd hands each MCP session a private Unix socket."""
import json
import os
import socket
from mcp.server.fastmcp import FastMCP
from tb2_admin import register

CONTROL = "/run/recover-admin-v2-control.sock"


class ControlClient:
    def call(self, method, *args):
        with socket.socket(socket.AF_UNIX) as sock:
            # Execution carries an opaque, approval-bound request ID rather
            # than an operation name. Allow the longest supported host effect
            # to return its receipt; authorization and one-shot claims remain
            # entirely in the controller. Other RPC deadlines are unchanged.
            sock.settimeout(630 if method=="operation_execute" else 250)
            sock.connect(CONTROL)
            sock.sendall(json.dumps([method, args]).encode() + b"\n")
            with sock.makefile("rb") as stream:
                reply = json.loads(stream.readline(8193))
        if "result" not in reply:
            raise RuntimeError(reply.get("error", "release control unavailable"))
        return reply["result"]

    def request(self, action, commit, source=None):
        return self.call("request", action, commit, source)

    def execute(self, request_id, fingerprint, action):
        return self.call("execute", request_id, fingerprint, action)

    def status(self, commit):
        return self.call("status", commit)


class OperationClient(ControlClient):
    def authorization_mode(self):
        return self.call('operation_authorization')['mode']

    def execute_shell(self,request_id,fingerprint):
        return self.call('shell_execute',request_id,fingerprint)

    def inspect(self,method,arguments):
        return self.call('operation_inspect',method,arguments)

    def history(self):
        return self.call('operation_history')
    def request(self, operation, arguments):
        return self.call("operation_request", operation, arguments)

    def execute(self, request_id, fingerprint):
        return self.call("operation_execute", request_id, fingerprint)

    def status(self, request_id):
        return self.call("operation_status", request_id)


def serve():
    server = FastMCP("Recover Admin V2")
    register(server, ControlClient(), OperationClient())

    @server.tool()
    def connector_revision():
        """Return the signed revision serving this MCP session."""
        return {"commit": os.environ["RECOVER_ADMIN_COMMIT"]}

    server.run(transport="stdio")


def main():
    from legacy_stdio import run
    run(serve)


if __name__ == "__main__":
    main()

