"""Root host controller isolated from the source/test executor.

Only the authenticated approval-controller UID may call this socket. The root
controller re-reads the exact recorded passkey approval and keeps its own durable
one-shot ledger. The unprivileged source worker never receives root authority.
"""
from contextlib import closing,contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import stat
import struct
import subprocess
import time
import uuid
import approval_intent
from admin_operation_spec import canonical,digest,check_intent
from host_operation_spec import validate,patch_document,FIELDS,FORBIDDEN,IDENT,GOLD_MUTATIONS
from vm_release import trusted

CONFIG=Path('/etc/recover-admin-v2/host-operations.json')
STATE=Path('/var/lib/recover-admin-host')


def trusted_directory(path):
    path=Path(path)
    for entry in (*reversed(path.parents),path):
        info=entry.lstat()
        if info.st_uid!=0 or info.st_mode&0o022 or not stat.S_ISDIR(info.st_mode):
            raise PermissionError('protected root directory required')
    return path


def document(path):
    raw=trusted(Path(path)).read_bytes()
    if len(raw)>65536:raise ValueError('bounded root configuration required')
    return json.loads(raw)


def configuration(path=CONFIG):
    cfg=document(path)
    if set(cfg)!={'version','units','configurations','databases','cleanup','approval_database'} or cfg['version']!=1:
        raise ValueError('invalid host policy')
    if cfg['approval_database']!='/var/lib/recover-approval/passkeys.sqlite':raise ValueError('wrong approval ledger')
    if type(cfg['units']) is not list or len(cfg['units'])>30:raise ValueError('bounded service policy required')
    for name in cfg['units']:validate('host_service',dict(service=name,action='start'))
    for kind in ('configurations','databases','cleanup'):
        if type(cfg[kind]) is not dict or len(cfg[kind])>30:raise ValueError('bounded resource policy required')
        for name,item in cfg[kind].items():
            if not IDENT.fullmatch(name):raise ValueError('invalid resource name')
            if kind=='databases':
                if not isinstance(item,str) or not Path(item).is_absolute() or not item.endswith('.sqlite'):raise ValueError('invalid database resource')
            elif kind=='configurations':
                if type(item) is not dict or set(item)!={'path','values'} or not Path(item['path']).is_absolute() or type(item['values']) is not dict:
                    raise ValueError('invalid configuration resource')
                for key,values in item['values'].items():
                    if (not IDENT.fullmatch(key) or FORBIDDEN.search(key) or type(values) is not list
                            or not 1<=len(values)<=20 or any(type(v) not in (str,int,bool) for v in values)):
                        raise ValueError('finite non-sensitive configuration policy required')
            elif (type(item) is not dict or set(item)!={'path','minimum_age_seconds'}
                    or not Path(item['path']).is_absolute() or type(item['minimum_age_seconds']) is not int
                    or item['minimum_age_seconds']<86400):raise ValueError('bounded retention policy required')
    return cfg


def run(argv,timeout=30):
    return subprocess.run(argv,capture_output=True,text=True,timeout=timeout,
        env={'PATH':'/usr/bin:/bin','LC_ALL':'C','HOME':'/nonexistent'},check=True)


def service_state(unit):
    raw=run(['/usr/bin/systemctl','show','--property=LoadState,ActiveState,SubState,MainPID,NRestarts,Type,Result,ExecMainStatus,ExecMainStartTimestampMonotonic,ExecMainExitTimestampMonotonic','--',unit]).stdout
    fields={'LoadState','ActiveState','SubState','MainPID','NRestarts','Type','Result','ExecMainStatus','ExecMainStartTimestampMonotonic','ExecMainExitTimestampMonotonic'}
    return {k:v for line in raw.splitlines() for k,sep,v in [line.partition('=')] if sep and k in fields}


class Host:
    def __init__(self,cfg,root=STATE,*,connect_approval=None,clock=time.time):
        self.cfg,self.root,self.clock=cfg,Path(root),clock
        self.connect_approval=connect_approval or (lambda:sqlite3.connect(Path(cfg['approval_database']).as_uri()+'?mode=ro',uri=True))

    def records(self):
        records=document('/etc/recover-admin-v2/host-operators.json')['credentials']
        if type(records) is not list or not 1<=len(records)<=20:raise ValueError('bounded trusted root credentials required')
        if len({r['id'] for r in records})!=len(records):raise ValueError('duplicate root credential')
        from host_passkey import decode
        from webauthn.helpers import decode_credential_public_key
        for row in records:
            if (set(row)!={'id','public_key','operator','sign_count','enabled'}
                    or not isinstance(row['operator'],str) or not row['operator']
                    or type(row['enabled']) is not bool or type(row['sign_count']) is not int or row['sign_count']<0
                    or not isinstance(row['id'],str) or not isinstance(row['public_key'],str)
                    or not 1<=len(row['id'])<=2048 or not 1<=len(row['public_key'])<=4096):
                raise ValueError('invalid trusted root public record')
            if not decode(row['id']):raise ValueError('empty root credential identifier')
            decode_credential_public_key(decode(row['public_key']))
        return records

    def passkeys(self):
        from host_passkey import Passkeys
        return Passkeys(self.root/'receipts.sqlite',self.operator,self.records(),clock=self.clock)

    def intent(self,request_id,fingerprint):
        with closing(self.connect_approval()) as db:
            db.execute('PRAGMA query_only=ON');intent,actual=approval_intent.load(db,request_id,self.operator)
        check_intent(intent)
        if actual!=fingerprint or intent['parameters']['operation'] not in FIELDS:
            raise PermissionError('root host transaction mismatch')
        p=intent['parameters']
        if self.plan(p['operation'],p['arguments'])['plan_digest']!=p['plan_digest']:
            raise PermissionError('root host resources changed')
        return intent

    def options(self,request_id,fingerprint):
        with self.lock():return self.passkeys().options(self.intent(request_id,fingerprint),fingerprint)

    def approve(self,request_id,fingerprint,response):
        with self.lock():return self.passkeys().complete(self.intent(request_id,fingerprint),fingerprint,response)

    def capabilities(self):
        from connector_authorization import load
        owner_mode=load(self.operator) is not None
        enabled=0
        if not owner_mode:
            try:enabled=sum(row['operator']==self.operator and row['enabled'] is True for row in self.records())
            except (OSError,ValueError,KeyError,TypeError):enabled=0
        configured=[name for name,key in (('host_service','units'),('host_configure','configurations'),
            ('host_database_backup','databases'),('host_cleanup','cleanup')) if self.cfg[key]]
        return dict(status='resources_configured' if (enabled or owner_mode) and configured else 'provisioning_required',
            root_controller_connected=True,public_verifier_ready=bool(enabled),public_credentials_enabled_count=enabled,
            configured_mutation_kinds=configured,resource_effects_require_separate_verification=True,services=self.cfg['units'],
            configurations={name:sorted(item['values']) for name,item in self.cfg['configurations'].items()},
            databases=sorted(self.cfg['databases']),cleanup_profiles=sorted(self.cfg['cleanup']),
            approval='authenticated_connector' if owner_mode else 'exact_transaction_passkey',
            executor='dedicated_root_host_controller',execution_effect='none')

    def status(self,request_id,fingerprint):
        path=self.root/'receipts.sqlite'
        if not path.exists():return dict(status='not_claimed',execution_effect='none',root_claim_recorded=False)
        trusted(path)
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='claims'").fetchone():
                return dict(status='not_claimed',execution_effect='none',root_claim_recorded=False)
            columns={row[1] for row in db.execute('PRAGMA table_info(claims)')}
            if 'operator' not in columns:
                legacy=db.execute('SELECT 1 FROM claims WHERE request_id=? AND fingerprint=?',(request_id,fingerprint)).fetchone()
                if not legacy:return dict(status='not_claimed',execution_effect='none',root_claim_recorded=False)
                return dict(status='legacy_receipt_unattributed',execution_effect='unknown',root_claim_recorded=True,
                            evidence_gap='root_ledger_has_no_operator_column')
            completed='completed_at' if 'completed_at' in columns else 'NULL'
            row=db.execute('SELECT result,claimed_at,'+completed+' FROM claims WHERE request_id=? AND fingerprint=? AND operator=?',
                (request_id,fingerprint,self.operator)).fetchone()
            if not row and db.execute('SELECT 1 FROM claims WHERE request_id=? AND fingerprint=? AND operator IS NULL',
                    (request_id,fingerprint)).fetchone():
                return dict(status='legacy_receipt_unattributed',execution_effect='unknown',root_claim_recorded=True,
                            evidence_gap='legacy_claim_operator_not_recorded')
        if not row:return dict(status='not_claimed',execution_effect='none',root_claim_recorded=False)
        if row[0] is None:return dict(status='unknown',execution_effect='unknown',root_claim_recorded=True,request_id=request_id,
                                     root_claimed_at=row[1],root_completed_at=row[2])
        result=json.loads(row[0])
        return dict(result,host_receipt_recorded=True,request_id=request_id,root_claimed_at=row[1],root_completed_at=row[2])

    def inspect_config(self,resource):
        item=self.cfg['configurations'][resource];data=document(item['path'])
        values={key:data.get(key) for key in item['values']}
        if any(type(v) not in (str,int,bool,type(None)) for v in values.values()):raise ValueError('non-scalar configuration')
        return dict(resource=resource,values=values,allowed_values=item['values'],sha256=digest(data),execution_effect='none')

    def inspect_database(self,resource):
        from gold_qa_resource import RESOURCE,inspect_registered
        if resource==RESOURCE:
            return inspect_registered(self.cfg,self.clock())
        path=trusted(Path(self.cfg['databases'][resource]))
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            objects=db.execute("SELECT name,type FROM sqlite_master WHERE type IN ('table','view') ORDER BY name LIMIT 50").fetchall()
            integrity=db.execute('PRAGMA quick_check').fetchone()[0]
        return dict(resource=resource,objects=objects,integrity=integrity,bytes=path.stat().st_size,execution_effect='none')

    @staticmethod
    def _diagnostic_counts(lines):
        """Distinguish nonempty error fields from harmless JSON key names."""
        keys=('error','exception','timeout','failed','disk full')
        counts=dict.fromkeys(keys,0)
        structured=0
        for line in lines:
            try:
                value=json.loads(line)
            except (ValueError,TypeError,RecursionError):
                value=None
            if isinstance(value,dict):
                structured+=1
                errors=[v.lower() for k,v in value.items()
                        if (k=="error_type" or k.endswith("_error_type"))
                        and isinstance(v,str) and v.strip()]
                statuses=[value.get(k) for k in ("status","engine_status","market_status",
                          "account_snapshot_status","broker_journal_status")]
                counts["error"]+=bool(errors)
                counts["exception"]+=any("exception" in e for e in errors)
                counts["timeout"]+=any("timeout" in e for e in errors)
                counts["failed"]+=any(isinstance(v,str) and v.lower()=="failed" for v in statuses)
                counts["disk full"]+=any("disk full" in e for e in errors)
            else:
                lower=line.lower()
                for key in keys:
                    counts[key]+=key in lower
        return counts,structured

    def diagnostics(self,service,minutes=60):
        if service not in self.cfg['units'] or type(minutes) is not int or not 1<=minutes<=1440:
            raise ValueError('invalid diagnostic scope')
        result=run(['/usr/bin/journalctl','--no-pager','-u',service,'--since',f'{minutes} minutes ago','-n','3000','-o','cat'])
        lines=result.stdout.splitlines()
        counts,structured=self._diagnostic_counts(lines)
        return dict(service=service,state=service_state(service),journal_status='readable' if lines else 'empty',
            observed_lines=len(lines),structured_lines=structured,bounded=True,counts=counts,
            count_semantics='structured_nonempty_error_fields_or_failed_status; unstructured_keyword_matches',
            execution_effect='none')

    @contextmanager
    def lock(self):
        import fcntl
        trusted_directory(self.root);trusted_directory(self.root/'artifacts')
        fd=os.open(self.root/'lock',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX);yield
        finally:os.close(fd)

    def gold_release_verify(self,commit_sha,manifest_sha256):
        from gold_release_registry import Registry
        return Registry(self.root).inspect(commit_sha,manifest_sha256)

    def gold_control_observe(self,action,commit_sha,manifest_sha256):
        from gold_control_client import Control
        return Control().observe(action,commit_sha,manifest_sha256)

    def gold_control_plan(self,operation,args):
        from gold_control_client import Control
        registry=self.gold_release_verify(args['commit_sha'],args['manifest_sha256'])
        if not registry['registered']:raise PermissionError('Gold candidate not registered')
        if operation in ('gold_release_deploy','gold_resume') and not registry['signature_verified']:
            raise PermissionError('Gold release signature unverified')
        return dict(registry=registry,control=Control().plan(operation,**args))

    def resource(self,operation,args):
        validate(operation,args)
        if operation in GOLD_MUTATIONS:return self.gold_control_plan(operation,args)
        if operation=='gold_release_register':
            return self.gold_release_verify(**args)
        if operation=='shell_run':
            from shell_runtime import binding
            return binding(args,host_worker=True)
        if operation=='shell_cancel':
            from shell_jobs import Jobs
            return Jobs(self.operator).cancel_plan(args['job_id'])
        if operation=='host_service':
            if args['service'] not in self.cfg['units']:raise PermissionError('service not provisioned')
            state=service_state(args['service'])
            if state.get('LoadState')!='loaded':raise ValueError('service not loaded')
            return state
        if operation=='host_configure':
            item=self.cfg['configurations'][args['resource']];data=document(item['path'])
            if type(data) is not dict:raise ValueError('JSON object configuration required')
            for key,value in patch_document(args['patch_json']).items():
                if key not in item['values'] or not any(type(value) is type(v) and value==v for v in item['values'][key]):
                    raise PermissionError('configuration value not provisioned')
            return dict(sha256=digest(data))
        if operation=='host_database_backup':
            path=trusted(Path(self.cfg['databases'][args['resource']]))
            info=path.stat()
            return dict(path=str(path),device=info.st_dev,inode=info.st_ino)
        item=self.cfg['cleanup'][args['profile']];path=trusted_directory(item['path'])
        if not path.is_dir():raise ValueError('flat cache directory required')
        rows=[]
        for child in sorted(path.iterdir()):
            info=child.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
                raise PermissionError('cache contains untrusted entry')
            if self.clock()-info.st_mtime>=item['minimum_age_seconds']:
                rows.append(dict(name=child.name,size=info.st_size,mtime_ns=info.st_mtime_ns,inode=info.st_ino))
            if len(rows)>1000:raise ValueError('cache cleanup exceeds bound')
        return rows

    def authorization_digest(self):
        from connector_authorization import load
        grant=load(self.operator)
        return digest(dict(authorization=grant)) if grant is not None else digest(self.records())

    def plan(self,operation,arguments):
        state=self.resource(operation,arguments)
        return dict(plan_digest=digest(dict(operation=operation,arguments=arguments,configuration=self.cfg,state=state,
                                           trusted_operators=self.authorization_digest())))

    def authorize(self,rid,fp,operation,args,plan):
        if any(not isinstance(v,str) or len(v)!=64 for v in (rid,fp)):raise PermissionError('invalid approval binding')
        with closing(self.connect_approval()) as db:
            db.execute('PRAGMA query_only=ON')
            intent,actual=approval_intent.load(db,rid,self.operator)
            check_intent(intent)
            if actual!=fp or intent['parameters']!=dict(operation=operation,arguments=args,plan_digest=plan):
                raise PermissionError('host approval scope mismatch')
            from connector_authorization import configured_policy,connector_authorized
            policy=configured_policy(dict(operators=[self.operator],allowed_actions=['admin_operation']),self.operator)
            from host_operation_spec import standalone_passkey
            if not standalone_passkey(operation,args) and connector_authorized(policy,self.operator,intent):return
            row=db.execute('SELECT a.approved_at FROM recorded_approvals a JOIN credentials c ON c.id=a.credential_id AND c.operator=a.operator WHERE a.request_id=? AND a.operator=? AND a.fingerprint=?',
                (rid,self.operator,fp)).fetchone()
            if not row or not intent['created']<=row[0]<=int(self.clock())<intent['expires']:
                raise PermissionError('host passkey approval unavailable')
            self.passkeys().approved(intent,fp)

    def execute(self,operation,arguments,plan_digest,request_id,fingerprint):
        with self.lock():
            if self.plan(operation,arguments)['plan_digest']!=plan_digest:raise PermissionError('host resources changed; new approval required')
            self.authorize(request_id,fingerprint,operation,arguments,plan_digest)
            ledger=self.root/'receipts.sqlite'
            if ledger.exists():trusted(ledger)
            with closing(sqlite3.connect(ledger)) as db:
                os.chmod(ledger,0o600);db.execute('PRAGMA synchronous=FULL')
                db.execute('CREATE TABLE IF NOT EXISTS claims(request_id TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,operator TEXT NOT NULL,operation TEXT NOT NULL,claimed_at INTEGER NOT NULL,result TEXT,completed_at INTEGER,arguments_digest TEXT)');db.commit()
                columns={row[1] for row in db.execute('PRAGMA table_info(claims)')}
                if 'operator' not in columns:db.execute('ALTER TABLE claims ADD COLUMN operator TEXT')
                if 'completed_at' not in columns:db.execute('ALTER TABLE claims ADD COLUMN completed_at INTEGER')
                if 'arguments_digest' not in columns:db.execute('ALTER TABLE claims ADD COLUMN arguments_digest TEXT')
                db.commit()
                # Persist uncertainty BEFORE any host effect; a failed socket or
                # process never authorizes replay of a consumed request.
                with db:db.execute('INSERT INTO claims(request_id,fingerprint,operator,operation,claimed_at,result,completed_at,arguments_digest) VALUES (?,?,?,?,?,NULL,NULL,?)',(request_id,fingerprint,self.operator,operation,int(self.clock()),digest(dict(operation=operation,arguments=arguments))))
                try:
                    if operation in ('shell_run','shell_cancel'):
                        result=self.shell_effect(operation,arguments,request_id,fingerprint,plan_digest)
                    elif operation in GOLD_MUTATIONS:
                        from gold_control_client import Control
                        # Control.execute performs the same fresh plan itself,
                        # and Backend rechecks under its held writer boundary.
                        # Do not duplicate authenticated history collection
                        # after recording the one-shot host claim.
                        result=Control().execute(operation,**arguments,request_id=request_id,fingerprint=fingerprint)
                    else:result=self.effect(operation,arguments)
                except Exception as error:
                    result=dict(status='failed',execution_effect='host_effect_unconfirmed',error_type=type(error).__name__)
                with db:db.execute('UPDATE claims SET result=?,completed_at=? WHERE request_id=?',(canonical(result),int(self.clock()),request_id))
                return self.status(request_id,fingerprint)

    def shell_effect(self,operation,args,request_id,fingerprint,plan_digest):
        from shell_jobs import Jobs
        jobs=Jobs(self.operator)
        state=self.resource(operation,args)
        actual=digest(dict(operation=operation,arguments=args,configuration=self.cfg,state=state,
                           trusted_operators=self.authorization_digest()))
        if actual!=plan_digest:raise PermissionError('shell launch binding changed')
        if operation=='shell_cancel':return jobs.cancel(args['job_id'])
        return jobs.launch(uuid.uuid4().hex,request_id,fingerprint,state)

    def shell_capabilities(self):
        from shell_runtime import capabilities
        return capabilities(self.operator)

    def shell_status(self,job_id):
        from shell_jobs import Jobs
        return Jobs(self.operator).status(job_id)

    def shell_output(self,job_id,stream,offset=0,limit=2048):
        from shell_jobs import Jobs
        return Jobs(self.operator).output(job_id,stream,offset,limit)

    def shell_history(self,before=None,limit=5):
        from shell_jobs import Jobs
        return Jobs(self.operator).history(before,limit)

    def effect(self,operation,args):
        if operation=='gold_release_register':
            from gold_release_registry import Registry
            registered=Registry(self.root).register(**args)
            if registered.get('registered') is not True or registered.get('integrity_verified') is not True:
                raise RuntimeError('Gold review registration postcondition unverified')
            return dict(registered,review_status=registered['status'],status='succeeded',postcondition_verified=True)
        if operation=='host_service':
            before=service_state(args['service'])
            run(['/usr/bin/systemctl',args['action'],'--',args['service']],timeout=60)
            after=service_state(args['service']);active=after.get('ActiveState')=='active'
            passed=(not active and after.get('MainPID')=='0') if args['action']=='stop' else active and after.get('MainPID') not in ('0',None)
            if args['action'] in ('start','restart') and after.get('Type')=='oneshot':
                # Require a newly completed invocation, not a cached success.
                started=after.get('ExecMainStartTimestampMonotonic','')
                finished=after.get('ExecMainExitTimestampMonotonic','')
                previous=before.get('ExecMainStartTimestampMonotonic','')
                passed=(after.get('Result')=='success' and after.get('ExecMainStatus')=='0'
                        and all(isinstance(v,str) and v.isascii() and v.isdigit()
                                and len(v)<=20 for v in (started,finished,previous))
                        and int(started)>int(previous) and int(finished)>=int(started)
                        and after.get('MainPID')=='0'
                        and after.get('ActiveState') in ('active','inactive'))
            if args['action']=='restart' and after.get('Type')!='oneshot' and before.get('MainPID') not in ('0',None):
                passed=passed and after.get('MainPID')!=before['MainPID']
            return dict(status='succeeded' if passed else 'failed',execution_effect='service_'+args['action']+'_attempted',
                        service=args['service'],before=before,after=after,postcondition_verified=bool(passed))
        if operation=='host_configure':
            item=self.cfg['configurations'][args['resource']];path=Path(item['path']);data=document(path)
            patch=patch_document(args['patch_json']);data.update(patch)
            # Retain the entire prior file privately; tool receipts expose hashes
            # and changed key names only, never raw configuration values.
            backup=self.root/'artifacts'/(uuid.uuid4().hex+'.json');backup.write_bytes(path.read_bytes());os.chmod(backup,0o600)
            info=path.stat();temporary=path.parent/('.approved-config-'+secrets.token_hex(16))
            fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as stream:stream.write(canonical(data).encode());stream.flush();os.fsync(stream.fileno())
            os.chown(temporary,info.st_uid,info.st_gid);os.chmod(temporary,stat.S_IMODE(info.st_mode));os.replace(temporary,path)
            fd=os.open(path.parent,os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
            verified=document(path)==data
            return dict(status='succeeded' if verified else 'failed',execution_effect='configuration_written',
                        resource=args['resource'],changed_keys=sorted(patch),sha256=digest(data),backup=backup.name,
                        reload_performed=False,postcondition_verified=verified)
        if operation=='host_database_backup':
            source=trusted(Path(self.cfg['databases'][args['resource']]))
            path=self.root/'artifacts'/(uuid.uuid4().hex+'.sqlite')
            with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(path)) as dst:
                src.backup(dst);assert dst.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
            os.chmod(path,0o600)
            return dict(status='succeeded',execution_effect='database_backed_up',artifact=path.name,
                        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),postcondition_verified=True)
        rows=self.resource(operation,args);directory=Path(self.cfg['cleanup'][args['profile']]['path']);total=0
        for row in rows:
            path=directory/row['name'];info=path.lstat()
            if (info.st_ino,info.st_size,info.st_mtime_ns)!=(row['inode'],row['size'],row['mtime_ns']):raise ValueError('cache entry changed')
            path.unlink();total+=row['size']
        return dict(status='succeeded',execution_effect='expired_cache_files_removed',removed_files=len(rows),
                    removed_bytes=total,postcondition_verified=all(not (directory/r['name']).exists() for r in rows))


def serve(channel,cfg,operator,client_uid):
    peer=struct.unpack('3i',channel.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize('3i')))[1]
    if peer!=client_uid or peer==0:raise PermissionError('wrong host controller peer')
    from approval_rollback_ipc import read
    try:
        request=read(channel,65536);method=request.pop('method')
        if method not in ('plan','execute','options','approve','status','capabilities','inspect_config','inspect_database','diagnostics','shell_capabilities','shell_status','shell_output','shell_history','gold_release_verify','gold_control_observe'):raise ValueError('invalid host method')
        host=Host(cfg);host.operator=operator
        result=getattr(host,method)(**request);response={'result':result}
    except Exception as error:response={'error':'host_operation_denied_or_unconfirmed','error_type':type(error).__name__}
    channel.sendall(canonical(response).encode()+b'\n')


def main():
    import pwd
    if os.geteuid()!=0:raise PermissionError('root host controller required')
    cfg=configuration();policy=document('/etc/recover-admin-v2/control.json');operator=policy['operator']
    if operator not in policy['policy']['operators'] or 'admin_operation' not in policy['policy']['allowed_actions']:
        raise PermissionError('host administration disabled')
    with socket.socket(fileno=os.dup(0)) as channel:
        serve(channel,cfg,operator,pwd.getpwnam('recover-approval').pw_uid)


if __name__=='__main__':main()
