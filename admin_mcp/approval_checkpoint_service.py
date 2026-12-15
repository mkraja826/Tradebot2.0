"""No automatic bootstrap; signer identity only."""
from pathlib import Path
from approval_checkpoint_retention import retain

def main():
    retain("/var/lib/recover-checkpoint","/var/lib/recover-audit/archive.jsonl",Path("/etc/recover-audit/key").read_bytes(),"isolated",Path("/etc/recover-checkpoint/private.key").read_bytes())

if __name__=="__main__":
    main()
