import io
import unittest
from unittest.mock import Mock
from rollback_enrollment_overlay import overlay,ROUTE
from rollback_enrollment_page import HTML,JS

POLICY={"rp_id":"tradingbot.micirql.com","origin":"https://tradingbot.micirql.com",
        "operators":["owner"]}
ACCESS={"issuer":"https://fixture.cloudflareaccess.com","audience":"fixture",
        "allowed_subjects":["owner"]}

class OverlayTests(unittest.TestCase):
    def setUp(self):
        self.old=Mock(return_value=[b"old gateway"])
        self.protect_calls=[]
        def protect(app,issuer,audience,jwks,subjects):
            self.assertEqual((issuer,audience,subjects),(ACCESS["issuer"],ACCESS["audience"],ACCESS["allowed_subjects"]))
            def protected(env,start):
                self.protect_calls.append(env["PATH_INFO"])
                if not env.get("fixture_verified"):
                    start("403 Forbidden",[])
                    return [b"{}"]
                return app(dict(env,**{"recover.access_subject":env.get("fixture_subject"),
                                      "wsgi.url_scheme":"https"}),start)
            return protected
        self.app=overlay(self.old,POLICY,ACCESS,{},protect=protect)

    def call(self,path,method="GET",verified=True,subject="owner",host="tradingbot.micirql.com"):
        out={}
        def start(status,headers):out.update(status=status,headers=dict(headers))
        env={"PATH_INFO":path,"REQUEST_METHOD":method,"HTTP_HOST":host,
             "fixture_verified":verified,"fixture_subject":subject,"wsgi.input":io.BytesIO()}
        return out,b"".join(self.app(env,start))

    def test_exact_assets_with_existing_access_identity(self):
        for path,expected in ((ROUTE,HTML),(ROUTE+".js",JS)):
            r,b=self.call(path)
            self.assertEqual(r["status"],"200 OK")
            self.assertEqual(r["headers"]["Cache-Control"],"no-store")
            self.assertEqual(b,expected)
        self.old.assert_not_called()

    def test_no_forged_identity_or_wrong_host(self):
        for args in ({"verified":False},{"subject":"other"},{"host":"other.example"}):
            self.assertEqual(self.call(ROUTE,**args)[0]["status"],"403 Forbidden")
        self.old.assert_not_called()

    def test_no_enrollment_write_route(self):
        for path in (ROUTE,ROUTE+".js"):
            self.assertEqual(self.call(path,method="POST")[0]["status"],"405 Method Not Allowed")
        self.old.assert_not_called()

    def test_existing_approval_requests_unmodified(self):
        for path in ("/admin/approve","/admin/approve/review","/admin/approve/options","/admin/approve/complete",ROUTE+"/extra"):
            self.assertEqual(self.call(path,method="POST")[1],b"old gateway")
            self.assertEqual(self.old.call_args.args[0]["PATH_INFO"],path)
        self.assertEqual(self.protect_calls,[])

    def test_proposed_override_is_exact_fixed_program(self):
        from pathlib import Path
        from rollback_enrollment_prepare import proposed_override
        directory=Path("/opt/recover-admin-v2/enrollment-overlays")/("a"*40)
        self.assertEqual(proposed_override(directory),(
            "[Service]\nExecStart=\nExecStart=/opt/recover-admin-v2/venv/bin/python -I -B "
            +str(directory/"rollback_enrollment_overlay.py")+"\n").encode())
