"""Independent root WebAuthn proof ledger for privileged host operations."""
import base64
from contextlib import closing
import hashlib
import json
import secrets
import os
import re
import sqlite3
import time
from webauthn import verify_authentication_response
from webauthn.helpers import parse_authentication_credential_json
from admin_operation_spec import canonical,digest

HOST='tradingbot.micirql.com'
ORIGIN='https://'+HOST
DOMAIN=b'recover-host-operation-v1\0'


def encode(raw):return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()
def decode(raw):
    if not isinstance(raw,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,4096}',raw):raise ValueError('invalid root public encoding')
    return base64.urlsafe_b64decode(raw+'='*(-len(raw)%4))


class Passkeys:
    def __init__(self,path,operator,records,*,clock=time.time):
        self.path,self.operator,self.records,self.clock=path,operator,records,clock

    def connection(self):
        db=sqlite3.connect(self.path)
        os.chmod(self.path,0o600)
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS root_challenges(request_id TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,intent_digest TEXT NOT NULL,challenge BLOB NOT NULL,expires INTEGER NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS root_approvals(request_id TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,intent_digest TEXT NOT NULL,credential_id TEXT NOT NULL,public_digest TEXT NOT NULL,approved_at INTEGER NOT NULL,proof_digest TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS root_counters(credential_id TEXT PRIMARY KEY,counter INTEGER NOT NULL)')
        db.commit()
        return db

    def record(self,identity):
        record=next(r for r in self.records if r['id']==identity and r['operator']==self.operator and r.get('enabled') is True)
        if type(record['sign_count']) is not int or record['sign_count']<0:raise ValueError('invalid trusted counter')
        return record

    def scope(self,intent):
        now=int(self.clock())
        if intent['operator']!=self.operator or not intent['created']<=now<intent['expires']:
            raise PermissionError('root approval expired or wrong operator')

    def options(self,intent,fingerprint):
        self.scope(intent);challenge=hashlib.sha256(DOMAIN+bytes.fromhex(fingerprint)+secrets.token_bytes(32)).digest()
        ids=[r['id'] for r in self.records if r['operator']==self.operator and r.get('enabled') is True]
        if not ids:raise PermissionError('no trusted root operator credential')
        with closing(self.connection()) as db:
            if db.execute('SELECT 1 FROM root_approvals WHERE request_id=?',(intent['request_id'],)).fetchone():raise PermissionError('root approval already recorded')
            with db:db.execute('INSERT OR REPLACE INTO root_challenges VALUES (?,?,?,?,?)',
                (intent['request_id'],fingerprint,digest(intent),challenge,min(intent['expires'],int(self.clock())+60)))
        return dict(fingerprint=fingerprint,rpId=HOST,challenge=encode(challenge),
                    allowCredentials=[dict(type='public-key',id=identity) for identity in ids])

    def complete(self,intent,fingerprint,response):
        self.scope(intent)
        raw=canonical(response)
        if len(raw)>65536:raise ValueError('bounded root assertion required')
        credential=parse_authentication_credential_json(raw);record=self.record(encode(credential.raw_id))
        with closing(self.connection()) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                row=db.execute('SELECT fingerprint,intent_digest,challenge,expires FROM root_challenges WHERE request_id=?',(intent['request_id'],)).fetchone()
                if not row or row[:2]!=(fingerprint,digest(intent)) or int(self.clock())>=row[3]:raise PermissionError('root challenge unavailable')
                saved=db.execute('SELECT counter FROM root_counters WHERE credential_id=?',(record['id'],)).fetchone()
                counter=max(record['sign_count'],saved[0] if saved else 0)
                result=verify_authentication_response(credential=credential,expected_challenge=row[2],
                    expected_rp_id=HOST,expected_origin=ORIGIN,credential_public_key=decode(record['public_key']),
                    credential_current_sign_count=counter,require_user_verification=True)
                self.scope(intent)
                if result.credential_id!=credential.raw_id:raise ValueError('root credential mismatch')
                db.execute('INSERT INTO root_approvals VALUES (?,?,?,?,?,?,?)',
                    (intent['request_id'],fingerprint,digest(intent),record['id'],digest(record),int(self.clock()),hashlib.sha256(raw.encode()).hexdigest()))
                db.execute('INSERT OR REPLACE INTO root_counters VALUES (?,?)',(record['id'],result.new_sign_count))
                db.execute('DELETE FROM root_challenges WHERE request_id=?',(intent['request_id'],));db.commit()
            except BaseException:db.rollback();raise
        return dict(status='approved',fingerprint=fingerprint,independent_root_verification=True)

    def approved(self,intent,fingerprint):
        self.scope(intent)
        with closing(self.connection()) as db:
            row=db.execute('SELECT fingerprint,intent_digest,credential_id,public_digest,approved_at FROM root_approvals WHERE request_id=?',(intent['request_id'],)).fetchone()
        if not row or row[:2]!=(fingerprint,digest(intent)):raise PermissionError('independent root passkey approval unavailable')
        if digest(self.record(row[2]))!=row[3] or not intent['created']<=row[4]<intent['expires']:
            raise PermissionError('root credential revoked or changed')
        return True
