"""Bounded streaming output filter; raw child output must never be persisted.

Known secret values supplement credential and private-key patterns. This cannot
prevent an explicitly authorized root program from encoding or exfiltrating an
unknown secret. It is output hygiene, not a sandbox for hostile root programs.
"""
import codecs
import re

REDACTED = '[REDACTED]'
CREDENTIAL = re.compile(
    r'(?i)(?:authorization|proxy-authorization|cookie|set-cookie|password|passwd|'
    r'api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|'
    r'private[_-]?key|secret|token)[\x22\x27]?\s*[=:]')
PRIVATE_BEGIN = re.compile(r'-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----')
PRIVATE_END = re.compile(r'-----END (?:[A-Z0-9]+ )*PRIVATE KEY-----')


class OutputFilter:
    def __init__(self, secrets=(), line_limit=8192):
        if type(line_limit) is not int or not 128 <= line_limit <= 65536:
            raise ValueError('bounded line filter required')
        if len(secrets) > 512 or any(type(s) is not str or not s or len(s) > 8192 for s in secrets):
            raise ValueError('bounded known-secret set required')
        self.secrets = sorted(set(secrets), key=len, reverse=True)
        self.decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        self.pending = ''
        self.private = False
        self.suppress = False
        self.closed = False
        self.line_limit = line_limit

    def line(self, value):
        was_private = self.private
        begins = PRIVATE_BEGIN.search(value) is not None
        if begins:
            self.private = True
        if self.private:
            if PRIVATE_END.search(value):
                self.private = False
            return '' if was_private else REDACTED + '\n'
        # Suppress the entire credential-bearing line, including JSON values.
        if CREDENTIAL.search(value) or re.search(r'(?i)bearer\s+\S+', value):
            return REDACTED + '\n'
        # Multiline secret values require conservatively suppressing their
        # constituent nonempty lines as well as their full representation.
        for secret in self.secrets:
            for fragment in secret.splitlines() or [secret]:
                if fragment:
                    value = value.replace(fragment, REDACTED)
        return value

    def feed(self, data, final=False):
        if self.closed or type(data) is not bytes:
            raise ValueError('open bytes stream required')
        text = self.decoder.decode(data, final=final)
        result = []
        # Retain incomplete lines so neither split field names nor split values
        # reach storage. Bound pathological lines without exposing any prefix.
        for char in text:
            if self.suppress:
                if char == '\n':
                    self.suppress = False
                continue
            self.pending += char
            if len(self.pending) > self.line_limit:
                if PRIVATE_BEGIN.search(self.pending):
                    self.private = True
                result.append(REDACTED + ' oversized output line\n')
                self.pending = ''
                self.suppress = char != '\n'
            elif char == '\n':
                result.append(self.line(self.pending))
                self.pending = ''
        if final:
            if self.pending:
                result.append(self.line(self.pending))
            self.pending = ''
            self.closed = True
        return ''.join(result).encode('utf-8')
