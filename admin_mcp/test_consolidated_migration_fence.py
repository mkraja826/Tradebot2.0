"""Disposable persistent marker fixtures; no live systemd changes."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from consolidated_migration_fence import arm,clear,inspect_marker,proposals,UNITS,MARKER,require_commissioned,dropin,DROPIN

class FenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"fence"
        self.rid="a"*64
        self.plan="b"*64

    def test_arm_persists_and_is_idempotent_for_exact_claim(self):
        arm(self.rid,self.plan,self.path)
        self.assertTrue(self.path.exists())
        self.assertEqual(inspect_marker(self.path)["request_id"],self.rid)
        arm(self.rid,self.plan,self.path)
        self.assertEqual(inspect_marker(self.path)["plan_sha256"],self.plan)

    def test_conflicting_claim_cannot_replace_marker(self):
        arm(self.rid,self.plan,self.path)
        with self.assertRaises(FileExistsError):arm("c"*64,self.plan,self.path)
        with self.assertRaises(PermissionError):clear("c"*64,self.plan,lambda:True,self.path)
        self.assertTrue(self.path.exists())

    def test_incoherent_release_stays_fenced(self):
        arm(self.rid,self.plan,self.path)
        with self.assertRaises(PermissionError):clear(self.rid,self.plan,lambda:False,self.path)
        self.assertTrue(self.path.exists())
        clear(self.rid,self.plan,lambda:True,self.path)
        self.assertIsNone(inspect_marker(self.path))

    def test_torn_marker_and_symlink_fail_closed(self):
        self.path.touch(mode=0o600)
        with self.assertRaises(ValueError):arm(self.rid,self.plan,self.path)
        self.assertTrue(self.path.exists())
        self.path.unlink()
        self.path.symlink_to(Path(self.tmp.name)/"absent")
        with self.assertRaises(OSError):arm(self.rid,self.plan,self.path)

    def test_only_fixed_admin_units_are_fenced(self):
        result=proposals()
        self.assertEqual(len(result),len(UNITS))
        for name in UNITS:
            key="/etc/systemd/system/"+name+".d/"+DROPIN
            self.assertEqual(result[key],"[Unit]\nConditionPathExists=!"+str(MARKER)+"\n")
            self.assertNotIn("gold",name)

    def test_commissioning_checks_effective_conditions(self):
        class File:
            def read_bytes(self):return dropin()
        queried=[]
        def show(*args):
            name=args[1]
            queried.append(name)
            path="/etc/systemd/system/"+name.replace("@commissioning-inspect.service","@.service")+".d/"+DROPIN
            return "LoadState=loaded\nNeedDaemonReload=no\nDropInPaths="+path+"\n"
        valid=lambda name:[["ConditionPathExists",False,True,str(MARKER),0]]
        with patch("vm_release.trusted",return_value=File()):
            self.assertTrue(require_commissioned(show,valid))
            self.assertIn("recover-admin-v2@commissioning-inspect.service",queried)
            for invalid in ([],[["ConditionPathExists",False,False,str(MARKER),0]],
                            [["ConditionPathExists",True,True,str(MARKER),0]],
                            [["ConditionPathExists",False,True,str(MARKER),0]]*2):
                with self.assertRaises(PermissionError):
                    require_commissioned(show,lambda name:invalid)
            with self.assertRaises(RuntimeError):
                require_commissioned(lambda *args:show(*args).replace("NeedDaemonReload=no","NeedDaemonReload=yes"),valid)
