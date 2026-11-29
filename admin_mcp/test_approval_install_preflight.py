import os
import tempfile
import unittest
from pathlib import Path
from approval_install_preflight import check_path,check_identities,check_candidate

class PreflightTests(unittest.TestCase):
    def test_distinct(self):
        check_identities(1001,1002,1003)
    def test_root(self):
        with self.assertRaises(ValueError): check_identities(0,1002,1003)
    def test_shared(self):
        with self.assertRaises(ValueError): check_identities(1001,1001,1003)
    def test_commit(self):
        check_candidate("a"*40,"a"*40)
        with self.assertRaises(ValueError): check_candidate("a"*40,"b"*40)
    def test_permissions_and_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"key"
            p.write_bytes(b"test")
            p.chmod(0o600)
            check_path(p,os.getuid(),os.getgid(),0o600)
            p.chmod(0o644)
            with self.assertRaises(ValueError): check_path(p,os.getuid(),os.getgid(),0o600)
            q=Path(d)/"link"
            q.symlink_to(p)
            with self.assertRaises(ValueError): check_path(q,os.getuid(),os.getgid(),0o777)

class SignerPathTests(unittest.TestCase):
    def setUp(self):
        from approval_rollback_service import protected,protected_read,check_sidecars
        self.protected=protected
        self.read=protected_read
        self.sidecars=check_sidecars
        self.uid=os.geteuid()
        # CI checkout has trusted ancestors; /tmp is intentionally rejected.
        self.temp=tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.key=self.root/"key"
        self.key.write_bytes(b"test")
        self.key.chmod(0o600)

    def test_descriptor_read(self):
        self.assertEqual(self.read(self.key,self.uid,0o600,4),b"test")
        with self.assertRaises(ValueError): self.read(self.key,self.uid,0o600,3)

    def test_symlink_ancestor(self):
        real=self.root/"real"
        real.mkdir(mode=0o700)
        (real/"key").write_bytes(b"test")
        (real/"key").chmod(0o600)
        link=self.root/"link"
        link.symlink_to(real,target_is_directory=True)
        with self.assertRaises(OSError): self.protected(link/"key",self.uid,0o600)

    def test_writable_ancestor(self):
        for mode in (0o770,0o707):
            self.root.chmod(mode)
            try:
                with self.assertRaises(PermissionError): self.protected(self.key,self.uid,0o600)
            finally: self.root.chmod(0o700)

    def test_hardlink(self):
        os.link(self.key,self.root/"alias")
        with self.assertRaises(PermissionError): self.protected(self.key,self.uid,0o600)

    def test_sidecars(self):
        self.sidecars(self.root,self.uid)
        for suffix in ("-wal","-shm","-journal"):
            p=self.root/("approvals.sqlite"+suffix)
            p.symlink_to(self.key)
            with self.assertRaises(OSError): self.sidecars(self.root,self.uid)
            p.unlink()
            p.write_bytes(b"")
            p.chmod(0o644)
            with self.assertRaises(PermissionError): self.sidecars(self.root,self.uid)
            p.chmod(0o600)
            self.sidecars(self.root,self.uid)
            p.unlink()

    def test_protected_database_roundtrip(self):
        import sqlite3
        from contextlib import closing
        from approval_rollback_service import protected_database
        p=self.root/"approvals.sqlite"
        with closing(sqlite3.connect(p)) as db:
            db.execute("CREATE TABLE probe(value INTEGER)")
            db.commit()
        p.chmod(0o600)
        with protected_database(self.root,self.uid) as db:
            db.execute("INSERT INTO probe VALUES (1)")
            db.commit()
        with protected_database(self.root,self.uid) as db:
            self.assertEqual(db.execute("SELECT value FROM probe").fetchall(),[(1,)])

    def test_protected_database_substitution(self):
        import sqlite3
        from contextlib import closing
        from approval_rollback_service import protected_database
        p=self.root/"approvals.sqlite"
        with closing(sqlite3.connect(p)) as db:
            db.execute("CREATE TABLE probe(value INTEGER)")
            db.commit()
        p.chmod(0o600)
        with self.assertRaises(PermissionError):
            with protected_database(self.root,self.uid):
                p.rename(self.root/"old")
                p.write_bytes(b"replacement")
                p.chmod(0o600)

    def test_state_directory_substitution(self):
        import sqlite3
        from contextlib import closing
        from approval_rollback_service import protected_database
        state=self.root/"state"
        state.mkdir(mode=0o700)
        p=state/"approvals.sqlite"
        with closing(sqlite3.connect(p)) as db:
            db.execute("CREATE TABLE probe(value INTEGER)")
            db.commit()
        p.chmod(0o600)
        moved=self.root/"moved"
        with self.assertRaisesRegex(PermissionError,"state directory substitution"):
            with protected_database(state,self.uid):
                state.rename(moved)
                state.mkdir(mode=0o700)
        self.assertFalse(p.exists())
        with protected_database(moved,self.uid) as db:
            self.assertEqual(db.execute("SELECT * FROM probe").fetchall(),[])

    def test_pinned_database_rejects_sidecar_links(self):
        import sqlite3
        from contextlib import closing
        from approval_rollback_service import protected_database
        p=self.root/"approvals.sqlite"
        with closing(sqlite3.connect(p)) as db:
            db.execute("CREATE TABLE probe(value INTEGER)")
            db.commit()
        p.chmod(0o600)
        for suffix in ("-wal","-shm","-journal"):
            sidecar=self.root/("approvals.sqlite"+suffix)
            for link in (lambda: sidecar.symlink_to(self.key),lambda: os.link(self.key,sidecar)):
                link()
                try:
                    with self.assertRaises(PermissionError):
                        with protected_database(self.root,self.uid):
                            self.fail("unsafe sidecar accepted")
                finally: sidecar.unlink()
        with protected_database(self.root,self.uid) as db:
            self.assertEqual(db.execute("SELECT * FROM probe").fetchall(),[])
