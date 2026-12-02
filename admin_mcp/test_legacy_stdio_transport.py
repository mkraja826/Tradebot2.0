"""Exercise real subprocess framing and the installed pinned MCP SDK."""
import importlib.util
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile


class LegacyTransportTests(unittest.TestCase):
    def start(self, real=False):
        directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup)
        archive=Path(directory.name)/'connector.pyz'
        source=Path(__file__).parent
        with zipfile.ZipFile(archive,'w') as z:
            z.write(source/'legacy_stdio.py','legacy_stdio.py')
            if real:
                for p in source.glob('*.py'):
                    if not p.name.startswith('test_') and p.name!='legacy_stdio.py':z.write(p,p.name)
                z.writestr('__main__.py',(source/'vm_connector.py').read_bytes())
            else:
                z.writestr('__main__.py',
                    'import sys\nfrom legacy_stdio import run\ndef serve():\n'
                    ' for raw in sys.stdin.buffer:\n  sys.stdout.buffer.write(raw);sys.stdout.buffer.flush()\n'
                    'run(serve)\n')
        env={k:v for k,v in os.environ.items() if k in ('PATH','SystemRoot','SYSTEMROOT')}
        env['RECOVER_ADMIN_COMMIT']='a'*40
        p=subprocess.Popen([sys.executable,'-I',str(archive)],stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,bufsize=0)
        def stop():
            if p.poll() is None:
                p.terminate()
                try:p.wait(timeout=10)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            for stream in (p.stdin,p.stdout,p.stderr):
                try:stream.close()
                except OSError:pass
        self.addCleanup(stop)
        responses=queue.Queue()
        def read():
            for raw in p.stdout:responses.put(raw)
        threading.Thread(target=read,daemon=True).start()
        return p,responses

    def receive(self,responses):
        try:return responses.get(timeout=15)
        except queue.Empty:self.fail('MCP response timed out')

    def test_probe_does_not_reach_child_and_other_bytes_are_unchanged(self):
        p,q=self.start()
        probe=b'{"jsonrpc":"2.0","id":"openai-mcp-discover","method":"server/discover"}\n'
        p.stdin.write(probe);p.stdin.flush()
        self.assertEqual(json.loads(self.receive(q))['error']['code'],-32601)
        raw='  {"jsonrpc":"2.0", "id":7,"method":"tools/call","params":{"script":"printf \'€\'\\n: ","cwd":"/tmp"}} \n'.encode()
        p.stdin.write(raw);p.stdin.flush()
        self.assertEqual(self.receive(q),raw)
        p.stdin.close();self.assertEqual(p.wait(timeout=10),0)

    def test_oversized_input_fails_without_forwarding_it(self):
        p,q=self.start()
        p.stdin.write(b'x'*(1048576+1));p.stdin.flush();p.stdin.close()
        self.assertNotEqual(p.wait(timeout=10),0)
        self.assertTrue(q.empty())

    @unittest.skipUnless(importlib.util.find_spec('mcp'),'pinned MCP SDK required; installed Linux CI exercises this')
    def test_real_sdk_discovery_duplicate_initialize_and_tool_call(self):
        p,q=self.start(real=True)
        def rpc(method,params,identity=None):
            message=dict(jsonrpc='2.0',method=method,params=params)
            if identity is not None:message['id']=identity
            p.stdin.write(json.dumps(message).encode()+b'\n');p.stdin.flush()
            if identity is not None:
                result=json.loads(self.receive(q));self.assertEqual(result.get('id'),identity);return result
        result=rpc('server/discover',{},'openai-mcp-discover')
        self.assertEqual(result['error']['code'],-32601)
        initialization=dict(protocolVersion='2024-11-05',capabilities={},clientInfo=dict(name='isolated-test',version='1'))
        for identity in (1,0):self.assertIn('result',rpc('initialize',initialization,identity))
        rpc('notifications/initialized',{})
        tools=rpc('tools/list',{},2)['result']['tools']
        names={t['name'] for t in tools}
        self.assertTrue({'shell_prepare','shell_execute','shell_status','shell_output',
                         'shell_cancel','shell_history','shell_capabilities'}.issubset(names))
        result=rpc('tools/call',dict(name='connector_revision',arguments={}),3)['result']
        self.assertFalse(result.get('isError',False))
        self.assertEqual(json.loads(result['content'][0]['text']),dict(commit='a'*40))
        p.stdin.close();self.assertEqual(p.wait(timeout=10),0)
