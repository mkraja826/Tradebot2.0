import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
import test_approval_http
import approval_execution
import approval_executor

class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.h=test_approval_http.HttpTests("test_review")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.f=self.h.f
        with closing(sqlite3.connect(self.h.path)) as db:
            approval_execution.initialize(db)
        self.binding={"request_id":self.f.rid,"fingerprint":self.f.fp}
    def assertion(self):
        s,opts,_=self.h.call("options",self.binding)
        self.assertEqual(s,200)
        self.f.opts=opts
        return dict(self.binding,challenge=opts["challenge"],response=self.f.assertion())
    def dry(self):
        with closing(sqlite3.connect(self.h.path,timeout=10)) as db:
            return approval_executor.dry_run(db,self.f.policy,"alice",self.f.rid,self.f.fp,"a"*40)
    def test_full_chain(self):
        self.assertEqual(self.h.call()[0],200)
        with self.assertRaises(PermissionError): self.dry()
        self.assertEqual(self.h.call("complete",self.assertion())[0],200)
        self.assertFalse(self.dry()["executed"])
        with self.assertRaises(PermissionError): self.dry()
    def test_concurrent_assertions(self):
        body=self.assertion()
        token=self.h.token()
        barrier=Barrier(4,timeout=10)
        def attempt(_):
            barrier.wait()
            return self.h.call("complete",body,token=token)[0]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(attempt,range(4)))
        self.assertEqual(sorted(results),[200,403,403,403])
        with closing(sqlite3.connect(self.h.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM recorded_approvals").fetchone()[0],1)
    def test_invalid_signature_no_execution(self):
        body=self.assertion()
        body["response"]=self.f.assertion(bad=True)
        self.assertNotEqual(self.h.call("complete",body)[0],200)
        with self.assertRaises(PermissionError): self.dry()
    def test_no_http_mutation_routes(self):
        for route in ("execute","deploy","restart","claim","issue","outcome"):
            self.assertEqual(self.h.call(route)[0],404)
    def test_revoked_operator_after_approval(self):
        self.assertEqual(self.h.call("complete",self.assertion())[0],200)
        self.f.policy["operators"].remove("alice")
        with self.assertRaises(PermissionError): self.dry()
    def test_concurrent_end_to_end_claim(self):
        self.assertEqual(self.h.call("complete",self.assertion())[0],200)
        barrier=Barrier(4,timeout=10)
        def attempt(_):
            barrier.wait()
            try: return self.dry()["status"]
            except PermissionError: return "denied"
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sorted(pool.map(attempt,range(4))),["denied"]*3+["dry_run_completed"])
        with closing(sqlite3.connect(self.h.path)) as db:
            self.assertEqual(db.execute("SELECT event FROM execution_audit ORDER BY event_id").fetchall(),[("claimed",),("dry_run_completed",)])
