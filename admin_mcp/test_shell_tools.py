import unittest
from unittest.mock import Mock
from shell_tools import register,TOOL_NAMES


class ShellToolTests(unittest.TestCase):
    def setUp(self):
        self.handlers={}
        server=Mock()
        server.tool.side_effect=lambda:lambda function:self.handlers.setdefault(function.__name__,function)
        self.manager=Mock()
        register(server,self.manager)

    def test_existing_connector_surface_has_all_seven_tools(self):
        self.assertEqual(set(self.handlers),set(TOOL_NAMES))

    def test_prepare_preserves_multiline_payload_and_does_not_execute(self):
        script='printf hello\r\nprintf error >&2\nexit 7\n'
        self.handlers['shell_prepare'](script,'/tmp','root',30,4096)
        self.manager.request.assert_called_once_with('shell_run',dict(script=script,cwd='/tmp',identity='root',timeout_seconds='30',output_limit_bytes='4096'))
        self.manager.execute_shell.assert_not_called()

    def test_execution_accepts_only_approval_binding(self):
        self.handlers['shell_execute']('a'*64,'b'*64)
        self.manager.execute_shell.assert_called_once_with('a'*64,'b'*64)
        with self.assertRaises(ValueError):self.handlers['shell_execute']('a'*64,'modified')

    def test_cancellation_prepares_new_transaction(self):
        self.handlers['shell_cancel']('c'*32)
        self.manager.request.assert_called_once_with('shell_cancel',{'job_id':'c'*32})
        self.manager.execute_shell.assert_not_called()

    def test_reads_never_claim_approvals(self):
        self.handlers['shell_status']('c'*32)
        self.handlers['shell_output']('c'*32,'stderr',0,100)
        self.handlers['shell_history']()
        self.handlers['shell_capabilities']()
        self.assertEqual(self.manager.inspect.call_count,4)
        self.manager.request.assert_not_called()
        self.manager.execute_shell.assert_not_called()


if __name__=='__main__':unittest.main()
