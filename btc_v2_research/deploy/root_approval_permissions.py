"""CI-only real Linux UID boundary. No production paths, services or credentials."""
import grp
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from btc_v2_research.deploy.install_approval import configure_directory


def main():
    if os.geteuid()!=0:raise PermissionError('isolated_permissions_test_requires_root')
    gid=grp.getgrnam('nogroup').gr_gid
    with tempfile.TemporaryDirectory(prefix='recover-btc-permissions-',dir='/opt') as d:
        directory=Path(d);public=directory/'public.json';private=directory/'btc-demo.env'
        public.write_text(json.dumps({'test_public_verifier':True}));os.chown(public,0,gid);os.chmod(public,0o640)
        private.write_text('TEST_ONLY_NO_CREDENTIALS');os.chmod(private,0o600)
        code='from btc_v2_research.demo_activation import secure_document;import sys;assert secure_document(sys.argv[1])["test_public_verifier"]'
        command=['setpriv','--reuid=65534','--regid='+str(gid),'--clear-groups',sys.executable,'-c',code,str(public)]
        assert subprocess.run(command,capture_output=True).returncode!=0
        configure_directory(directory,group='nogroup')
        assert directory.stat().st_mode&0o777==0o750
        assert subprocess.run(command,capture_output=True).returncode==0
        assert subprocess.run(['setpriv','--reuid=65534','--regid='+str(gid),'--clear-groups',
                               'test','-r',str(private)]).returncode!=0
        assert private.stat().st_mode&0o777==0o600
        assert directory.stat().st_uid==0
    print('ROOT_UID_BOUNDARY_PASSED public_verifier_readable private_credentials_denied no_group_write')


if __name__=='__main__':main()
