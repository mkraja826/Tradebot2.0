"""Typed host operations; no command strings or caller-selected filesystem paths."""
import json
import re
from shell_spec import FIELDS as SHELL_FIELDS, validate as validate_shell

FIELDS={
    'host_service':{'service','action'},
    'host_configure':{'resource','patch_json'},
    'host_database_backup':{'resource'},
    'host_cleanup':{'profile'},
    'gold_release_register':{'commit_sha','manifest_sha256'},
}
GOLD_MUTATIONS=('gold_entry_pause','gold_checkpoint','gold_release_deploy','gold_release_rollback','gold_resume')
FIELDS.update({name:{'commit_sha','manifest_sha256','state_digest'} for name in GOLD_MUTATIONS})
FIELDS.update(SHELL_FIELDS)


def standalone_passkey(operation, arguments):
    """Require operator presence for this demo switch, rollback and resume."""
    return (operation in ('gold_release_deploy', 'gold_release_rollback', 'gold_resume')
            and arguments.get('commit_sha') == '4c98e9b6fbd1cca8db07e85f04a914c5408c1668')


IDENT=re.compile(r'[a-z][a-z0-9_-]{0,63}\Z')
FORBIDDEN=re.compile(r'secret|password|credential|token|api.?key|private|account.?id|parent.?id',re.I)


def patch_document(raw):
    if not isinstance(raw,str) or len(raw.encode())>8192:raise ValueError('bounded configuration patch required')
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('duplicate configuration key')
            result[key]=value
        return result
    doc=json.loads(raw,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError('finite configuration values required')))
    if type(doc) is not dict or not 1<=len(doc)<=20:raise ValueError('flat configuration patch required')
    for key,value in doc.items():
        if (not isinstance(key,str) or not IDENT.fullmatch(key) or FORBIDDEN.search(key)
                or type(value) not in (str,int,bool) or isinstance(value,str) and len(value)>160):
            raise ValueError('non-sensitive scalar configuration required')
    return doc


def validate(operation,arguments):
    if operation in SHELL_FIELDS:return validate_shell(operation,arguments)
    if operation not in FIELDS or type(arguments) is not dict or set(arguments)!=FIELDS[operation]:
        raise ValueError('unsupported host operation')
    if any(type(v) is not str or '\0' in v for v in arguments.values()):raise ValueError('invalid host argument')
    if operation=='host_service':
        if (not re.fullmatch(r'(?:recover-|tb2-)[a-zA-Z0-9_.@-]{1,100}\.service',arguments['service'])
                or arguments['action'] not in ('start','stop','restart')):raise ValueError('invalid service action')
    elif operation in GOLD_MUTATIONS:
        if not re.fullmatch(r'[0-9a-f]{40}',arguments['commit_sha']) or any(not re.fullmatch(r'[0-9a-f]{64}',arguments[key]) for key in ('manifest_sha256','state_digest')):raise ValueError('exact Gold operation binding required')
    elif operation=='gold_release_register':
        if not re.fullmatch(r'[0-9a-f]{40}',arguments['commit_sha']) or not re.fullmatch(r'[0-9a-f]{64}',arguments['manifest_sha256']):raise ValueError('exact Gold review binding required')
    elif operation=='host_configure':
        if not IDENT.fullmatch(arguments['resource']):raise ValueError('invalid configuration resource')
        patch_document(arguments['patch_json'])
    elif not IDENT.fullmatch(next(iter(arguments.values()))):raise ValueError('invalid host resource')
    return dict(arguments)
