import hashlib
import unittest

from shell_spec import script_digest, validate


class ShellTransactionTests(unittest.TestCase):
    def args(self, **changes):
        result = dict(script='printf "%s\\n" "$(id -u)"\r\nexit 7\n', cwd='/tmp',
                      identity='root', timeout_seconds='300', output_limit_bytes='65536')
        result.update(changes)
        return result

    def test_multiline_and_bash_syntax_preserved_byte_for_byte(self):
        arguments = self.args()
        self.assertEqual(validate('shell_run', arguments), arguments)
        self.assertEqual(script_digest(arguments), hashlib.sha256(arguments['script'].encode()).hexdigest())
        self.assertNotEqual(script_digest(arguments), script_digest(self.args(script=arguments['script'].replace('\r\n', '\n'))))

    def test_arbitrary_owner_command_has_no_command_allowlist(self):
        for script in ('sudo apt-get update', 'systemctl status example', 'python3 - <<\'PY\'\nprint(1)\nPY',
                       'iptables -L', 'git status', 'psql --version'):
            self.assertEqual(validate('shell_run', self.args(script=script))['script'], script)

    def test_reject_ambiguous_or_unbounded_payloads(self):
        for changes in ({'script': ''}, {'script': 'a\0b'}, {'script': '\ud800'}, {'script': 'a'*24001},
                        {'cwd': '../tmp'}, {'cwd': '//tmp'}, {'cwd': '/tmp/../etc'}, {'cwd': '/tmp/'},
                        {'cwd': '/tmp\n'}, {'identity': 'sudo'}, {'timeout_seconds': '0300'},
                        {'timeout_seconds': '604801'}, {'output_limit_bytes': '1048577'}):
            with self.subTest(changes=repr(changes)):
                with self.assertRaises(ValueError): validate('shell_run', self.args(**changes))
        with self.assertRaises(ValueError): validate('shell_run', dict(self.args(), extra='ignored'))

    def test_cancel_requires_exact_job_identity(self):
        self.assertEqual(validate('shell_cancel', {'job_id': 'a'*32}), {'job_id': 'a'*32})
        for job in ('../other', 'a'*31, 'A'*32, 'a'*32+'\n'):
            with self.assertRaises(ValueError): validate('shell_cancel', {'job_id': job})


if __name__ == '__main__':
    unittest.main()
