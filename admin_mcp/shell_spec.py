"""Exact shell transaction format. Validation never rewrites approved bytes.

This module grants no execution privilege. The independent root controller must
bind this payload to its target, resolved identity, cwd inode and public verifier.
"""
import hashlib
import posixpath
import re

FIELDS = {
    'shell_run': {'script', 'cwd', 'identity', 'timeout_seconds', 'output_limit_bytes'},
    'shell_cancel': {'job_id'},
}
MAX_SCRIPT_BYTES = 24000
MAX_TIMEOUT_SECONDS = 604800
MAX_OUTPUT_BYTES = 1048576


def decimal(value, minimum, maximum):
    if not re.fullmatch(r'[1-9][0-9]{0,9}', value):
        raise ValueError('canonical positive decimal required')
    number = int(value)
    if not minimum <= number <= maximum:
        raise ValueError('shell resource bound exceeded')
    return number


def validate(operation, arguments):
    if operation not in FIELDS or type(arguments) is not dict or set(arguments) != FIELDS[operation]:
        raise ValueError('exact shell arguments required')
    if any(type(v) is not str or '\0' in v for v in arguments.values()):
        raise ValueError('shell arguments must be NUL-free strings')
    if operation == 'shell_cancel':
        if not re.fullmatch(r'[0-9a-f]{32}', arguments['job_id']):
            raise ValueError('invalid shell job identity')
        return dict(arguments)
    try:
        script = arguments['script'].encode('utf-8', errors='strict')
        cwd_bytes = arguments['cwd'].encode('utf-8', errors='strict')
    except UnicodeError:
        raise ValueError('valid UTF-8 required') from None
    if not 1 <= len(script) <= MAX_SCRIPT_BYTES:
        raise ValueError('bounded nonempty shell script required')
    cwd = arguments['cwd']
    if (not cwd.startswith('/') or cwd.startswith('//') or
            posixpath.normpath(cwd) != cwd or len(cwd_bytes) > 4096 or
            any(ord(c) < 32 or ord(c) == 127 for c in cwd)):
        raise ValueError('canonical absolute Linux working directory required')
    if arguments['identity'] not in ('user', 'root'):
        raise ValueError('explicit user or root identity required')
    decimal(arguments['timeout_seconds'], 1, MAX_TIMEOUT_SECONDS)
    decimal(arguments['output_limit_bytes'], 1, MAX_OUTPUT_BYTES)
    return dict(arguments)


def script_digest(arguments):
    validate('shell_run', arguments)
    return hashlib.sha256(arguments['script'].encode('utf-8')).hexdigest()
