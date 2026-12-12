"""Review archive identity is independent of the developer's Git checkout."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('v22_package',ROOT/'releases/gold-v22/package_review.py')
package=importlib.util.module_from_spec(spec);spec.loader.exec_module(package)


class ReviewPackageTests(unittest.TestCase):
    def test_exact_committed_source_across_checkout_line_endings(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            def git(*args):
                return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.DEVNULL)
            git('init');git('config','user.name','Fixture');git('config','user.email','fixture@example.test')
            modules=['strategy_registry.py','strategy_analytics.py','shadow_pipeline.py','signal_hypotheses.py',
                     'offline_replay.py','policy_preview.py','dashboard/__init__.py','dashboard/backend.py']
            files=['releases/gold-v22/source/recover_trading/example.py',
                   'releases/gold-v22-dashboard/source/src/tradebot/example.py',
                   'admin_mcp/enrollment_ingress.py','admin_mcp/enrollment_key_cache.py',
                   *['research/gold_v22/'+name for name in modules]]
            for name in files:
                path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'# committed\n')
            git('config','core.autocrlf','false');git('add','.');git('commit','-m','fixture')
            html=root/'dashboard-next/dist/index.html';html.parent.mkdir(parents=True)
            html.write_bytes(b'<html>\n</html>\n')
            first=package.build(root,root/'first')
            git('config','core.autocrlf','true')
            (root/files[0]).write_bytes(b'# dirty uncommitted source\r\n')
            html.write_bytes(b'<html>\r\n</html>\r\n')
            second=package.build(root,root/'second')
            self.assertEqual(first,second)
            with tarfile.open(root/'second/gold-v22-review.tar') as archive:
                self.assertEqual(archive.extractfile('gold/recover_trading/example.py').read(),b'# committed\n')
                manifest=json.load(archive.extractfile('review-manifest.json'))
                self.assertFalse(manifest['trading_authorized'])


if __name__=='__main__':unittest.main()
