"""Build the actual stdio MCP application and its unsigned release manifest."""
import argparse
import hashlib
import json
import re
import subprocess
import zipfile
from pathlib import Path


def git_read(repo, *arguments, text=False):
    """Read the explicitly selected repository, including an authorized reader UID.

    Match the Admin preflight's scoped ownership exception. Never write global
    Git configuration or trust other repositories through a wildcard.
    """
    root = Path(repo).resolve(strict=True)
    return subprocess.check_output(
        ['git', '-c', 'safe.directory='+str(root), '-C', str(root), *arguments], text=text)


def build(repo, revision, sequence, dest):
    if not re.fullmatch("[0-9a-f]{40}", revision) or sequence < 1:
        raise ValueError("exact Git commit and positive release sequence required")
    sources = {}
    for member, filename in (("__main__.py", "vm_connector.py"), ("tb2_admin.py", "tb2_admin.py"),
        ('ema_runtime.py', 'ema_runtime.py'),
        ('ema_package.py', 'ema_package.py'),
                             ("legacy_stdio.py", "legacy_stdio.py"),
                             ("admin_operation_spec.py", "admin_operation_spec.py"),
                             ("shell_spec.py", "shell_spec.py"),
                             ("shell_tools.py", "shell_tools.py"),
                             ("service_inventory.py", "service_inventory.py"),
                             ("btc_v3_monitor.py", "btc_v3_monitor.py"),
                             ("build_vm_connector.py", "build_vm_connector.py"),
                             ("build_release_package.py", "build_release_package.py"),
                             ("consolidated_package.py", "consolidated_package.py")):
        sources[member] = git_read(repo, 'show', f'{revision}:admin_mcp/{filename}')
    sources['host_operation_spec.py']=git_read(repo,'show',f'{revision}:admin_mcp/host_operation_spec.py')
    dest.mkdir(mode=0o755, exist_ok=False)
    archive = dest / "connector.pyz"
    with zipfile.ZipFile(archive, "x") as output:
        for name, data in sources.items():
            output.writestr(zipfile.ZipInfo(name), data)
    archive.chmod(0o644)
    manifest = {"commit": revision, "sequence": sequence,
                "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
    manifest_path = dest / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, separators=(",", ":")))
    manifest_path.chmod(0o644)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("repo", type=Path)
    p.add_argument("revision")
    p.add_argument("sequence", type=int)
    p.add_argument("destination", type=Path)
    args = p.parse_args()
    build(args.repo, args.revision, args.sequence, args.destination)

