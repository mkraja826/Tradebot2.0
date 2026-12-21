import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from research.gold_v23.decision_evidence import Store
from research.gold_v23.evidence_retention import archive,inspect


class Trust(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d=Path(t.name)
        self.s=Store(self.d/"private"/"test",reserve=0)
        self.dest=self.d/"archive.gz"
        self.s.append(dict(at=10))

    def rejected(self):
        for fn in (self.s.recent,lambda:self.s.references("e"),lambda:inspect(self.s),
                   lambda:archive(self.s,self.dest,1,20),lambda:self.s.append(dict(at=11))):
            with self.assertRaises(PermissionError):fn()
        self.assertFalse(self.dest.exists())

    @unittest.skipUnless(os.name=="posix","Linux identities")
    def test_modes(self):
        for p in (self.s.path,self.s.path.parent):
            mode=p.stat().st_mode
            p.chmod(mode|0o044)
            self.rejected()
            p.chmod(mode)
        with patch("os.geteuid",return_value=os.geteuid()+1):self.rejected()
        self.assertEqual(self.s.recent(),[dict(at=10)])

    def test_links(self):
        os.link(self.s.path,self.d/"alias")
        self.rejected()

    @unittest.skipUnless(os.name=="posix","Linux paths")
    def test_symlink(self):
        p=self.s.path
        p.rename(p.with_suffix(".copy"))
        p.symlink_to(p.with_suffix(".copy"))
        self.rejected()

    def test_missing_no_create(self):
        p=self.d/"missing"/"db"
        with self.assertRaises(FileNotFoundError):Store(p).recent()
        self.assertFalse(p.parent.exists())
