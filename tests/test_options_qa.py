import json
from pathlib import Path
import tempfile
import unittest
from tradebot.options_qa import response

class OptionsQARoutes(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory();self.addCleanup(self.d.cleanup);self.p=Path(self.d.name)
        self.doc=dict(mode='sanitized_read_only_options_QA',observed_at=100,execution_enabled=False,autonomous_ready=False,positions=0)
        self.write();(self.p/'index.html').write_text('Order transmission disabled')
    def write(self):(self.p/'latest.json').write_text(json.dumps(self.doc))
    def test_json_and_html(self):
        data,mime=response('/api/options/readiness',self.p,100)
        self.assertEqual(json.loads(data)['positions'],0);self.assertIn('json',mime)
        self.assertIn(b'disabled',response('/options-readiness/',self.p,100)[0])
    def test_stale_future(self):
        for now in (99,281):
            with self.assertRaises(ValueError):response('/api/options/readiness',self.p,now)
    def test_enabled(self):
        self.doc['execution_enabled']=True;self.write()
        with self.assertRaises(ValueError):response('/options-readiness/',self.p,100)
    def test_unknown_fields_removed(self):
        self.doc['api_secret']='DO_NOT_FORWARD';self.write()
        self.assertNotIn(b'DO_NOT_FORWARD',response('/api/options/readiness',self.p,100)[0])
    def test_no_arbitrary_path(self):
        self.assertIsNone(response('/options-readiness/../../etc/passwd',self.p,100))

if __name__=='__main__':unittest.main()
