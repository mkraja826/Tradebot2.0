"""Real ES256 gateway/root assertions for the exact shell transaction format."""
import approval_intent
import test_host_passkey as fixtures


class ShellPasskeyTests(fixtures.RootPasskeyTests):
    def setUp(self):
        super().setUp()
        self.rid,self.fp=approval_intent.create(self.db,self.policy,'alice','admin_operation',
            dict(operation='shell_run',arguments=dict(script='id -u\nprintf harmless\n',cwd='/',
                 identity='root',timeout_seconds='30',output_limit_bytes='4096'),plan_digest='a'*64))
        self.intent,_=approval_intent.load(self.db,self.rid,'alice')
        self.opts=self.root.options(self.intent,self.fp)

    def test_script_identity_and_timeout_cannot_be_swapped_after_assertion(self):
        self.root.complete(self.intent,self.fp,self.assertion())
        for key,value in (('script','id; printf changed'),('identity','user'),('cwd','/tmp'),('timeout_seconds','31')):
            changed=dict(self.intent,parameters=dict(self.intent['parameters'],
                         arguments=dict(self.intent['parameters']['arguments'],**{key:value})))
            with self.assertRaises(PermissionError):self.root.approved(changed,self.fp)
