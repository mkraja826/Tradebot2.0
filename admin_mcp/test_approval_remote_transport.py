import unittest
import sqlite3
import ssl
from unittest.mock import patch
from approval_remote_transport import dispatch,server_context,client_context

class TransportTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.writer="a"*64
        self.admin="b"*64
        self.obj={"op":"bootstrap","nonce":"c"*64,"checkpoint":{},"signature":"","extension":""}
    def call(self,peer,obj):
        return dispatch(self.db,peer,self.writer,self.admin,"isolated",b"",b"",obj)
    def test_writer_cannot_bootstrap(self):
        with self.assertRaises(PermissionError): self.call(self.writer,self.obj)
    def test_unknown_peer(self):
        with self.assertRaises(PermissionError): self.call("d"*64,{"op":"latest","nonce":"c"*64})
    def test_admin_cannot_write(self):
        with self.assertRaises(PermissionError): self.call(self.admin,dict(self.obj,op="retain"))
    @patch("approval_remote_transport.retain",return_value=({},b""))
    def test_bootstrap_role(self,retain):
        self.call(self.admin,self.obj)
        self.assertTrue(retain.call_args.kwargs["bootstrap"])
    def test_extra_field(self):
        with self.assertRaises(ValueError): self.call(self.writer,{"op":"latest","nonce":"c"*64,"bootstrap":True})
    def test_shared_role(self):
        with self.assertRaises(ValueError): dispatch(self.db,self.writer,self.writer,self.writer,"isolated",b"",b"",self.obj)
    @patch("ssl.SSLContext.load_cert_chain")
    @patch("ssl.SSLContext.load_verify_locations")
    def test_server_tls(self,ca,cert):
        ctx=server_context("ca","cert","key")
        self.assertEqual(ctx.minimum_version,ssl.TLSVersion.TLSv1_3)
        self.assertEqual(ctx.verify_mode,ssl.CERT_REQUIRED)

    def test_revoked_writer(self):
        with self.assertRaises(PermissionError):
            dispatch(self.db,self.writer,self.writer,self.admin,"isolated",b"",b"",{"op":"latest","nonce":"c"*64},revoked=[self.writer])
