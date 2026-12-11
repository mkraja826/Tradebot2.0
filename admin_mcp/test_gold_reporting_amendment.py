import hashlib,json,sqlite3,unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from gold_control_client import binding
from gold_runtime_gate import canonical
from gold_reporting_session import ReportingSession
import test_gold_reporting_session as fixtures

P=json.loads((Path(__file__).parent/"gold-amendment-policy.candidate.json").read_text())
OLD=P["base_composite_commit"];OM=P["base_manifest_sha256"]
NEW=P["commit"];NM=P["manifest_sha256"]
R=fixtures.R;F=fixtures.F;S=fixtures.S
class AmendmentReportingTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ReportingSessionTests()
        self.f.setUp();self.addCleanup(self.f.doCleanups)
        with self.f.locks():self.f.initialize()
        self.original=self.f.session
        doc=json.loads(self.original.path.read_bytes())
        doc.update(commit_sha=OLD,manifest_sha256=OM)
        self.original.path.write_bytes(canonical(doc))
        request=dict(binding("gold_release_deploy",OLD,OM),method="execute",
                     request_id=R,fingerprint=F,state_digest=S)
        self.result=dict(request_id=R,fingerprint=F,commit_sha=OLD,manifest_sha256=OM,
                         action="gold_release_deploy",status="succeeded",execution_effect="release_switch_verified",postcondition_verified=True)
        with closing(sqlite3.connect(self.original.ledger)) as db:
            db.execute("UPDATE gold_control_claims SET binding=?,result=? WHERE request_id=?",
                       (hashlib.sha256(canonical(request)).hexdigest(),json.dumps(self.result),R));db.commit()
        self.f.now=(self.f.now//300+1)*300+10
        self.f.add_episode("new",self.f.now//300*300)
        r=self.original.runtime
        self.runtime=SimpleNamespace(gate=SimpleNamespace(root=r.gate.root,commit=NEW,manifest=NM),
                                     source=r.source,account=r.account,owner=r.owner)
        self.candidate=ReportingSession(self.runtime,self.original.probe,ledger=self.original.ledger,trust=lambda p:p,
                            clock=lambda:self.f.now,amendment_policy=P)
    def test_epoch_and_numbering_preserved(self):
        before=self.original.path.read_bytes();journal=self.f.db.read_bytes()
        report=self.candidate.inspect()
        self.assertEqual(report["commit_sha"],NEW)
        self.assertEqual(report["epoch_origin_commit"],OLD)
        self.assertTrue(report["epoch_preserved"])
        self.assertFalse(report["trading_authorized"])
        self.assertEqual(report["reporting_start_utc"],json.loads(before)["start_utc"])
        projection=self.candidate.projection()
        self.assertEqual(projection["historical_episode_count"],1)
        self.assertEqual(projection["episodes"][0]["trade_number"],1)
        self.assertEqual(projection["next_trade_number"],2)
        self.assertIsNone(projection["session_pnl"])
        self.assertEqual(self.original.path.read_bytes(),before)
        self.assertEqual(self.f.db.read_bytes(),journal)
    def test_no_initialization_even_with_missing_epoch(self):
        self.original.path.unlink()
        with self.assertRaises(PermissionError):
            self.candidate.initialize(request_id=R,fingerprint=F,state_digest=S,checkpoint_manifest_sha256=fixtures.CHECKPOINT)
        self.assertFalse(self.original.path.exists())
    def test_wrong_origin_rejected(self):
        doc=json.loads(self.original.path.read_bytes());doc["commit_sha"]=NEW
        self.original.path.write_bytes(canonical(doc))
        with self.assertRaises(PermissionError):self.candidate.inspect()
    def test_pending_historical_claim_rejected(self):
        with closing(sqlite3.connect(self.original.ledger)) as db:
            db.execute("UPDATE gold_control_claims SET result=NULL WHERE request_id=?",(R,));db.commit()
        with self.assertRaises(PermissionError):self.candidate.inspect()
    def test_failed_historical_claim_rejected(self):
        self.result["status"]="failed"
        with closing(sqlite3.connect(self.original.ledger)) as db:
            db.execute("UPDATE gold_control_claims SET result=? WHERE request_id=?",(json.dumps(self.result),R));db.commit()
        with self.assertRaises(PermissionError):self.candidate.inspect()
    def test_wrong_candidate_rejected(self):
        p=dict(P,commit="0"*40)
        with self.assertRaises(PermissionError):
            ReportingSession(self.runtime,self.original.probe,amendment_policy=p)
    def test_existing_epoch_cannot_reset(self):
        before=self.original.path.read_bytes()
        with self.assertRaises(PermissionError):
            self.candidate.initialize(request_id=R,fingerprint=F,state_digest=S,checkpoint_manifest_sha256=fixtures.CHECKPOINT)
        self.assertEqual(self.original.path.read_bytes(),before)
