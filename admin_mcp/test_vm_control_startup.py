"""Regression coverage for the cold-start MCP health probe."""
import json
import socket
import unittest
from unittest.mock import MagicMock, patch
import vm_control


class ServingRevisionTests(unittest.TestCase):
    def fixture(self):
        sock = MagicMock()
        sock.__enter__.return_value = sock
        stream = sock.makefile.return_value.__enter__.return_value
        return sock, stream

    def test_cold_start_budget_and_real_revision_response(self):
        sock, stream = self.fixture()
        commit = "a" * 40
        def response(_limit):
            if stream.readline.call_count == 1:
                self.assertEqual(sock.settimeout.call_args.args, (45,))
                return json.dumps({"jsonrpc":"2.0","id":1,"result":{}}).encode()+b"\n"
            self.assertEqual(sock.settimeout.call_args.args, (8,))
            return json.dumps({"jsonrpc":"2.0","id":2,"result":{"content":[
                {"type":"text","text":json.dumps({"commit":commit})}]}}).encode()+b"\n"
        stream.readline.side_effect = response
        with patch.object(vm_control.socket, "socket", return_value=sock):
            self.assertEqual(vm_control.serving_revision(), commit)
        sock.connect.assert_called_once_with("/run/recover-admin-v2.sock")
        self.assertEqual([c.args for c in sock.settimeout.call_args_list], [(45,), (8,)])
        self.assertEqual([json.loads(c.args[0])["method"] for c in stream.write.call_args_list],
                         ["initialize", "notifications/initialized", "tools/call"])
        self.assertEqual(json.loads(stream.write.call_args_list[-1].args[0])["params"],
                         {"name":"connector_revision","arguments":{}})

    def test_initialization_timeout_fails_closed(self):
        sock, stream = self.fixture()
        stream.readline.side_effect = socket.timeout("startup deadline")
        with patch.object(vm_control.socket, "socket", return_value=sock):
            with self.assertRaises(TimeoutError):
                vm_control.serving_revision()
        sock.settimeout.assert_called_once_with(45)
        self.assertEqual(stream.write.call_count, 1)

    def test_wrong_response_id_rejected(self):
        sock, stream = self.fixture()
        stream.readline.return_value = b'{"jsonrpc":"2.0","id":99,"result":{}}\n'
        with patch.object(vm_control.socket, "socket", return_value=sock):
            with self.assertRaisesRegex(RuntimeError, "MCP health response mismatch"):
                vm_control.serving_revision()


if __name__ == "__main__":
    unittest.main()
