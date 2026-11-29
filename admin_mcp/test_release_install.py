import hashlib
import tempfile
import unittest
from pathlib import Path
from build_release_package import build
from install_isolated_candidate import install

class InstallTests(unittest.TestCase):
    def test_staging(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as d:
            archive=Path(d)/"candidate.tar.gz"
            build(archive)
            digest=hashlib.sha256(archive.read_bytes()).hexdigest()
            config=dict(root="/tmp/recover-isolated",operator="alice",policy={},health_port=18799,rollback_uid=1234)
            dest=Path("/tmp/recover-install-"+Path(d).name)
            import shutil
            self.addCleanup(shutil.rmtree,dest,True)
            with self.assertRaises(ValueError): install(archive,dest,config,"0"*64)
            self.assertFalse(dest.exists())
            with self.assertRaises(ValueError): install(archive,"/opt/recover-trading",config,digest)
            install(archive,dest,config,digest)
            self.assertTrue((dest/"approval_release_worker.py").is_file())
            self.assertEqual((dest/"isolated-config.json").stat().st_mode & 0o777,0o600)
            with self.assertRaises(FileExistsError): install(archive,dest,config,digest)
