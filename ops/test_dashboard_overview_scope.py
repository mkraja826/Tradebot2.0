import json,unittest
from types import SimpleNamespace
from unittest.mock import patch
from recover_trading import dashboard as d
class OverviewScopeTests(unittest.TestCase):
 def test_overview_and_gold_routes_keep_separate_data_roots(self):
  Handler=d.handler('/isolated-demo-root');h=object.__new__(Handler);out=[]
  h.headers={'Host':'127.0.0.1:18766'};h.server=SimpleNamespace(server_port=18766)
  h.send=lambda status,content,mime:out.append((status,json.loads(content)))
  with patch.object(d,'report',side_effect=lambda root,symbol:dict(root=root,symbol=symbol)):
   h.path='/api/overview';h.do_GET();self.assertEqual(out[-1][0],200)
   self.assertTrue(all(m['root']=='/isolated-demo-root' for m in out[-1][1]['markets']))
   with patch('recover_trading.gold_v2_dashboard.read_mark_status',return_value={}),patch('recover_trading.gold_v2_dashboard.read_mark_learning',return_value={}):
    h.path='/api/gold-v2';h.do_GET();self.assertEqual(out[-1][0],200)
   h.path='/api/overview';h.do_GET()
   self.assertTrue(all(m['root']=='/isolated-demo-root' for m in out[-1][1]['markets']))
 def test_dns_rebinding_protection_remains(self):
  h=object.__new__(d.handler('/unused'));out=[]
  h.headers={'Host':'untrusted.example'};h.server=SimpleNamespace(server_port=18766);h.path='/api/overview'
  h.send=lambda status,*_:out.append(status)
  h.do_GET();self.assertEqual(out,[403])
if __name__=='__main__':unittest.main()
