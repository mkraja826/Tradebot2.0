"""Shared, non-executing validation for passkey-bound administrative operations."""
import hashlib
import json
import re
from host_operation_spec import FIELDS as HOST_FIELDS,validate as validate_host

ENV = "recover-admin-operations"
ACTION = "admin_operation"
FIELDS = {
    "apply_patch": {"patch"}, "git_commit": {"message"}, "run_tests": set(),
    "sync_source": {"commit_sha"}, "restart_service": {"service"},
    "database_backup": {"relative"}, "create_snapshot": {"label"},
    "disk_cleanup": {"profile"}, "install_dependency": {"package", "version"},
    'switch_source_branch':{'branch','commit_sha'},'run_test_profile':{'profile'},
}
FIELDS.update(HOST_FIELDS)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def validate(operation, arguments):
    if operation in HOST_FIELDS:return validate_host(operation,arguments)
    if operation not in FIELDS or type(arguments) is not dict or set(arguments) != FIELDS[operation]:
        raise ValueError("unsupported operation or arguments")
    if any(type(value) is not str or "\0" in value for value in arguments.values()):
        raise ValueError("invalid argument")
    if operation == "apply_patch":
        patch = arguments["patch"]
        if not patch.startswith("diff --git ") or len(patch.encode()) > 60000:
            raise ValueError("bounded git patch required")
    elif operation == "git_commit":
        value = arguments["message"]
        if not 1 <= len(value) <= 200 or any(ord(c) < 32 for c in value):
            raise ValueError("invalid commit message")
    elif operation in ("sync_source",'switch_source_branch'):
        if not re.fullmatch("[0-9a-f]{40}", arguments["commit_sha"]):
            raise ValueError("exact commit required")
        if operation=='switch_source_branch' and (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_/-]{0,119}',arguments['branch'])
                or '..' in arguments['branch'] or '//' in arguments['branch'] or arguments['branch'].endswith('/')):
            raise ValueError('invalid branch')
    elif operation=='run_test_profile':
        if arguments['profile'] not in ('unittest','btc_v3','admin'):raise ValueError('unknown test profile')
    elif operation == "restart_service":
        if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.@-]{0,100}\\.service", arguments["service"]):
            raise ValueError("invalid unit")
    elif operation == "database_backup":
        if not re.fullmatch("[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*\\.sqlite", arguments["relative"]):
            raise ValueError("invalid snapshot name")
    elif operation == "disk_cleanup":
        if arguments["profile"] != "operations_cache":
            raise ValueError("only dedicated operations cache cleanup is supported")
    else:
        if any(not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", v) for v in arguments.values()):
            raise ValueError("invalid identifier")
    return dict(arguments)


def check_parameters(parameters):
    if (type(parameters) is not dict or set(parameters) != {"operation", "arguments", "plan_digest"}
            or not isinstance(parameters["plan_digest"], str)
            or not re.fullmatch("[0-9a-f]{64}", parameters["plan_digest"])):
        raise ValueError("invalid operation binding")
    validate(parameters["operation"], parameters["arguments"])


def check_intent(intent):
    if (intent.get("version") != 2 or intent.get("repository") != "mkraja826/Tradebot2.0"
            or intent.get("environment") != ENV or intent.get("mode") != "execute"
            or intent.get("action") != ACTION):
        raise ValueError("wrong administrative operation scope")
    check_parameters(intent.get("parameters"))
