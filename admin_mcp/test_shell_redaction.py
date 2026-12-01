import unittest
from shell_redaction import OutputFilter


class OutputRedactionTests(unittest.TestCase):
    def filtered(self, raw, secrets=(), stride=1):
        filter_ = OutputFilter(secrets)
        return b''.join(filter_.feed(raw[i:i+stride]) for i in range(0, len(raw), stride)) + filter_.feed(b'', final=True)

    def test_every_byte_chunk_boundary_is_private(self):
        raw = b'hello\nAuthorization: Bearer hidden\napi_key=hidden\nbye\n'
        for size in range(1, len(raw)+1):
            self.assertEqual(self.filtered(raw, stride=size), b'hello\n[REDACTED]\n[REDACTED]\nbye\n')

    def test_private_key_block_and_known_value(self):
        raw = b'-----BEGIN OPENSSH PRIVATE KEY-----\nkeymaterial\n-----END OPENSSH PRIVATE KEY-----\nknownsecret\n'
        self.assertEqual(self.filtered(raw, ['knownsecret']), b'[REDACTED]\n[REDACTED]\n')

    def test_json_credentials_and_long_private_key_header(self):
        self.assertEqual(self.filtered(b'{"api_key": "hidden"}\n'), b'[REDACTED]\n')
        filter_ = OutputFilter(line_limit=128)
        result = filter_.feed(b'-----BEGIN PRIVATE KEY-----' + b'x'*200 + b'\nmaterial\n-----END PRIVATE KEY-----\nok\n', final=True)
        self.assertNotIn(b'material', result)
        self.assertTrue(result.endswith(b'ok\n'))

    def test_never_return_partial_secret_line(self):
        filter_ = OutputFilter(['sensitive'])
        self.assertEqual(filter_.feed(b'sensi'), b'')
        self.assertEqual(filter_.feed(b'tive\n'), b'[REDACTED]\n')
        self.assertEqual(filter_.feed(b'password=oops', final=True), b'[REDACTED]\n')

    def test_utf8_and_stderr_content_preserved(self):
        self.assertEqual(self.filtered('diagnostic: café\nexit 7'.encode()), 'diagnostic: café\nexit 7'.encode())

    def test_oversized_line_has_no_prefix_leak(self):
        filter_ = OutputFilter(line_limit=128)
        result = filter_.feed(b'secret' * 100 + b'\nok\n', final=True)
        self.assertEqual(result, b'[REDACTED] oversized output line\nok\n')


if __name__ == '__main__':
    unittest.main()
