import json
import unittest
from legacy_stdio import discovery_error,write_frame


class DiscoveryNegotiationTests(unittest.TestCase):
    def test_partial_pipe_writes_do_not_truncate_frames(self):
        class ShortWriter:
            def __init__(self):self.output=bytearray()
            def write(self,raw):self.output.extend(raw[:3]);return min(3,len(raw))
            def flush(self):pass
        target=ShortWriter();raw='exact UTF-8 bytes: €\n'.encode()
        write_frame(target,raw)
        self.assertEqual(bytes(target.output),raw)

    def test_discovery_is_an_honest_unsupported_error_with_exact_id(self):
        for identity in ('openai-mcp-discover', 0, 103):
            raw=json.dumps(dict(jsonrpc='2.0',id=identity,method='server/discover',params={})).encode()
            result=json.loads(discovery_error(raw))
            self.assertEqual(result,dict(jsonrpc='2.0',id=identity,
                error=dict(code=-32601,message='Method not found')))
            self.assertNotIn('result',result)

    def test_only_valid_discovery_requests_are_intercepted(self):
        for raw in (b'bad json',b'[]',b'null',b'{}',
                    b'{"jsonrpc":"2.0","method":"server/discover"}',
                    b'{"jsonrpc":"2.0","method":"server/discover","id":true}',
                    b'{"jsonrpc":"1.0","method":"server/discover","id":1}',
                    b'{"jsonrpc":"2.0","method":"tools/call","id":1}'):
            with self.subTest(raw=raw):self.assertIsNone(discovery_error(raw))
