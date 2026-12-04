import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from recover_trading.gold_v2_qa_diagnostics import report


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.scan = self.root / 'scans.sqlite'
        with sqlite3.connect(self.scan) as db:
            db.execute('CREATE TABLE scans(boundary,started,finished,detail)')
        self.runtime = self.root / 'runtime.json'
        self.episodes = self.root / 'episodes.sqlite'

    def tearDown(self):
        self.temp.cleanup()

    def row(self, detail, stamp=1000):
        with sqlite3.connect(self.scan) as db:
            db.execute('INSERT INTO scans VALUES(?,?,?,?)', (900, stamp-1, stamp, json.dumps(detail)))

    def test_market_data_failure_exposed(self):
        self.row({'scan': {'data_status':'data_unusable','data_quality':{'300':{'status':'stale'}},'input_windows':{'300':{'bars':250,'last_closed_at':600}},'engine_candidates':[]},'errors':{}})
        d = report(self.scan, now=1010)
        self.assertEqual(d['scan']['latest']['frames']['300']['status'], 'stale')
        self.assertEqual(d['scan']['latest']['frames']['300']['age_seconds'], 410)
        self.assertEqual(d['scan']['latest_frame_blockers']['300s:stale'], 1)

    def test_missing_scan_is_not_no_candidate(self):
        self.row({'scan':None,'controller':{'status':'entry_receipt_missing_recovery_checked'}})
        d = report(self.scan, now=1010)['scan']['latest']
        self.assertIsNone(d['candidate_count'])
        self.assertEqual(d['controller']['status'], 'entry_receipt_missing_recovery_checked')
        self.assertEqual(d['data_status'], 'scan_unavailable')

    def test_runtime_and_episodes_are_separate(self):
        self.runtime.write_text(json.dumps({'symbol':'XAUTUSD','timestamp':1000,'execution_enabled':True,'controller':{'status':'closed'},'errors':{},'private':'do not export'}))
        with sqlite3.connect(self.episodes) as db:
            db.execute('CREATE TABLE gold_v2_episodes(client_id,seed)')
            db.execute('CREATE TABLE gold_v2_episode_observations(client_id,observed_at,result)')
            db.executemany('INSERT INTO gold_v2_episodes VALUES(?,?)',[('a','{}'),('b','{}')])
            db.execute('INSERT INTO gold_v2_episode_observations VALUES(?,?,?)',('a',1000,json.dumps({'status':'closed'})))
        d = report(self.scan,runtime_json=self.runtime,episode_db=self.episodes,now=1010)
        self.assertEqual(d['runtime']['controller']['status'],'closed')
        self.assertEqual(d['episodes']['unresolved'],1)
        self.assertNotIn('private',json.dumps(d))

    def test_absent_sources_do_not_create_files(self):
        p = self.root/'absent.sqlite'
        d = report(p,episode_db=p,now=1010)
        self.assertEqual(d['scan']['status'],'unavailable')
        self.assertIsNone(d['episodes']['unresolved'])
        self.assertFalse(p.exists())

    def test_latest_attempt_and_bounded_history(self):
        self.row({'scan':{'data_status':'observed','engine_candidates':[{}],'matches_engine':True}},1000)
        self.row({'scan':None},1010)
        d=report(self.scan,now=1020,limit=1)['scan']
        self.assertEqual(d['count'],1)
        self.assertEqual(d['latest']['data_status'],'scan_unavailable')

    def test_error_details_not_exported(self):
        self.row({'scan':None,'errors':{'cycle':'ValueError','message':'sensitive arbitrary text'}})
        d=report(self.scan,now=1010)['scan']['latest']['errors']
        self.assertEqual(d,{'cycle':'ValueError'})


if __name__ == '__main__':
    unittest.main()
