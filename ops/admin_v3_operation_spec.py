"""Pure operation specification; no privileged execution or approval issuance."""
import hashlib
import json
import re

UNIT = re.compile(r"[A-Za-z0-9_.@:-]{1,255}\.service\Z")
ACTIONS = frozenset(("start", "stop", "restart"))

def service_operation(action, unit):
    if action not in ACTIONS:
        raise ValueError("Unsupported action")
    if not isinstance(unit, str) or not UNIT.fullmatch(unit) or unit.startswith("-"):
        raise ValueError("Invalid service")
    payload = {"schema": "admin-v3-service-v1", "action": action, "unit": unit}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
    return {"payload": payload, "fingerprint": hashlib.sha256(encoded).hexdigest(),
            "requires_operator_approval": True, "execution_effect": "none"}
