import unittest
from unittest.mock import Mock
import tb2_admin

class RegistrationTests(unittest.TestCase):
    def test_release_tools_opt_in(self):
        class Server:
            def __init__(self): self.tools={}
            def tool(self):
                def add(fn):
                    self.tools[fn.__name__]=fn
                    return fn
                return add
        server=Server()
        tb2_admin.register(server)
        self.assertNotIn("execute_release",server.tools)
        manager=Mock()
        tb2_admin.register(server,manager)
        self.assertEqual(len(server.tools),len(tb2_admin.TOOLS)+3)
        server.tools["request_release"]("upgrade_isolated","b"*40,"a"*40)
        manager.request.assert_called_once_with("upgrade_isolated","b"*40,"a"*40)
        with self.assertRaises(ValueError):
            server.tools["execute_release"]("invalid","b"*64,"upgrade_isolated")
        manager.execute.assert_not_called()
        server.tools["execute_release"]("a"*64,"b"*64,"upgrade_isolated")
        manager.execute.assert_called_once_with("a"*64,"b"*64,"upgrade_isolated")
        server.tools["release_status"]("b"*40)
        manager.status.assert_called_once_with("b"*40)
