import importlib.util,json,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import host_operations as h

class OneShotReceipts(unittest.TestCase):
 def effect(self,before,after):
  host=h.Host({})
  with patch.object(h,'service_state',side_effect=[before,after]),patch.object(h,'run'):
   return host.effect('host_service',{'service':'tb2-gold-qa-export.service','action':'start'})
 def test_completed_oneshot_requires_a_new_successful_invocation(self):
  before={'ExecMainStartTimestampMonotonic':'10'}
  after={'Type':'oneshot','MainPID':'0','ActiveState':'inactive','Result':'success','ExecMainStatus':'0','ExecMainStartTimestampMonotonic':'20','ExecMainExitTimestampMonotonic':'21'}
  self.assertTrue(self.effect(before,after)['postcondition_verified'])
  self.assertFalse(self.effect(after,after)['postcondition_verified'])
  self.assertFalse(self.effect(before,dict(after,ExecMainStatus='1'))['postcondition_verified'])

class SanitizedExport(unittest.TestCase):
 def test_export_preserves_source_time_and_excludes_arbitrary_fields(self):
  source=Path(__file__).with_name('gold_qa_sanitized_export.py')
  if not source.exists():source=Path('/opt/tb2-admin/gold_qa_sanitized_export.py')
  spec=importlib.util.spec_from_file_location('exporter',source)
  module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);module.SOURCE=root/'source.sqlite';module.REPORT=root/'report.json';module.SNAPSHOT=root/'snapshot.sqlite'
   detail={'secret':'DO_NOT_EXPORT','scan':{'data_status':'observed','matches_engine':True,'setups':{'LONG':{'mark_test':{'adx':{'value':42,'operator':'>','threshold':25,'passed':True,'secret':'DO_NOT_EXPORT'}}}}}}
   with sqlite3.connect(module.SOURCE) as db:
    db.execute('create table scans(boundary,started,finished,detail)')
    db.execute('insert into scans values(?,?,?,?)',(100,101,102,json.dumps(detail)))
   module.export()
   data=json.loads(module.REPORT.read_text());self.assertEqual(data['scans'][0]['timestamp'],102)
   self.assertNotIn('DO_NOT_EXPORT',module.REPORT.read_text())
   with sqlite3.connect(module.SNAPSHOT) as db:
    self.assertNotIn('DO_NOT_EXPORT',db.execute('select detail from scans').fetchone()[0])
   with sqlite3.connect(module.SOURCE) as db:
    self.assertIn('DO_NOT_EXPORT',db.execute('select detail from scans').fetchone()[0])
if __name__=='__main__':unittest.main()
