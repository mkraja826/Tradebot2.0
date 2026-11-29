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
            sock.settimeout(30)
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


def main():
    server = FastMCP("Recover Admin V2")
    register(server, ControlClient())

    @server.tool()
    def connector_revision():
        """Return the signed revision serving this MCP session."""
        return {"commit": os.environ["RECOVER_ADMIN_COMMIT"]}

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
