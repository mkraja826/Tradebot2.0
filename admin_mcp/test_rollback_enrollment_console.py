import io
import json
import sqlite3
import unittest
from unittest.mock import patch
from contextlib import closing
import approval_web
from rollback_enrollment_console import options,decode
from rollback_enrollment_page import HTML,JS

POLICY={"rp_id":"tradingbot.micirql.com","origin":"https://tradingbot.micirql.com",
        "operators":["owner"],"allowed_actions":["rollback_version"]}
ACCESS={"issuer":"https://test.cloudflareaccess.com","audience":"fixture","allowed_subjects":["owner"]}

class EnrollmentBoundaryTests(unittest.TestCase):
    def test_distinct_handle_and_real_expiring_challenge(self):
        import hashlib
        import time
        with closing(sqlite3.connect(":memory:")) as db:
            o=options(db,POLICY,"owner")
            self.assertEqual(o["purpose"],"independent_rollback_enrollment")
            self.assertNotEqual(decode(o["user"]["id"]),hashlib.sha256(b"owner").digest())
            row=db.execute("SELECT challenge,operator,expires FROM enrollment_challenges").fetchone()
            self.assertEqual(row[:2],(decode(o["challenge"]),"owner"))
            self.assertGreater(row[2],time.time())
            self.assertLessEqual(row[2],time.time()+300)

    def test_denied_operator_and_action(self):
        with closing(sqlite3.connect(":memory:")) as db:
            with self.assertRaises(ValueError):options(db,POLICY,"other")
            with self.assertRaises(PermissionError):options(db,dict(POLICY,allowed_actions=[]),"owner")

    def test_static_assets_no_database_access(self):
        def denied_connect():raise AssertionError("database must not be opened")
        with patch.object(approval_web,"protect",side_effect=lambda app,*args:app):
            app=approval_web.application(denied_connect,POLICY,ACCESS,{})
        def call(path,method="GET",subject="owner"):
            response={}
            def start(status,headers):response.update(status=status,headers=dict(headers))
            result=b"".join(app({"PATH_INFO":path,"REQUEST_METHOD":method,
                                "recover.access_subject":subject,"wsgi.url_scheme":"https",
                                "HTTP_HOST":"tradingbot.micirql.com","wsgi.input":io.BytesIO(b"")},start))
            return response,result
        for path,expected in (("/admin/approve/rollback-enroll",HTML),
                              ("/admin/approve/rollback-enroll.js",JS)):
            response,body=call(path)
            self.assertEqual(response["status"],"200 OK")
            self.assertEqual(body,expected)
            self.assertEqual(response["headers"]["Cache-Control"],"no-store")
            self.assertEqual(call(path,subject="other")[0]["status"],"403 Forbidden")
            self.assertEqual(call(path,"POST")[0]["status"],"404 Not Found")
        self.assertNotIn(b"fetch(",JS)

if __name__=="__main__":unittest.main()
