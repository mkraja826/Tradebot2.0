import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from build_release_package import build
from install_isolated_candidate import install

class InstalledTests(unittest.TestCase):
    def test_installed_runtime(self):
        with tempfile.TemporaryDirectory() as d:
            suffix=Path(d).name
            dest=Path("/tmp/recover-install-"+suffix)
            state=Path("/tmp/recover-state-"+suffix)
            self.addCleanup(shutil.rmtree,dest,True)
            self.addCleanup(shutil.rmtree,state,True)
            archive=Path(d)/"candidate.tar.gz"
            build(archive)
            config=dict(root=str(state),operator="alice",policy={"operators":["alice"],"allowed_actions":["activate_isolated","upgrade_isolated","rollback_version"],"rp_id":"tradingbot.micirql.com","origin":"https://tradingbot.micirql.com"},health_port=18799,rollback_uid=os.geteuid()+1)
            install(archive,dest,config,hashlib.sha256(archive.read_bytes()).hexdigest())
            subprocess.run([sys.executable,"-c","import sys; from provision_isolated_state import provision; provision(sys.argv[1]); import approval_release_worker,approval_release_manager,approval_rollback_ipc",str(state)],cwd=dest,check=True,timeout=15)
            self.assertTrue((state/"approvals.sqlite").is_file())
            self.assertTrue((state/"ISOLATED_TEST_ONLY").is_file())
            self.assertTrue((dest/"recover-release-isolated.service").is_file())
            self.assertTrue((dest/"systemd/recover-rollback.service").is_file())
