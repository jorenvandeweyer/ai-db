import contextlib
import io
import json
import os
from pathlib import Path
import pwd
import tempfile
import unittest
from unittest.mock import patch

import ai_db


class URLTests(unittest.TestCase):
    def test_percent_encoded_credentials_and_database(self):
        parsed = ai_db.parse_url('postgresql://reader:p%40ss%27word@db.example/app%20db')
        self.assertEqual(parsed['password'], "p@ss'word")
        self.assertEqual(parsed['dbname'], 'app db')
        self.assertEqual(parsed['port'], '5432')

    def test_ipv6(self):
        self.assertEqual(ai_db.parse_url('postgres://u:p@[::1]:5434/db')['host'], '::1')

    def test_tableplus_metadata(self):
        self.assertEqual(ai_db.parse_url(
            'postgres://u:p@host/db?name=Private&env=prod&tLSMode=0&sslmode=disable')['host'], 'host')

    def test_unsupported_or_injected_values_do_not_leak_in_error(self):
        for suffix in ['?options=SECRET', '?sslcert=SECRET', '#SECRET', '%0ASECRET']:
            with self.subTest(suffix=suffix):
                with self.assertRaises(ValueError) as error:
                    ai_db.parse_url('postgres://u:p@host/db' + suffix)
                self.assertNotIn('SECRET', str(error.exception))

    def test_required_parts(self):
        for url in ['mysql://u:p@host/db', 'postgres://u@host/db',
                    'postgres://u:p@host/', 'postgres://u:p@host:99999/db']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                ai_db.parse_url(url)

    def test_connection_string_escaping(self):
        self.assertEqual(ai_db.quote("a'b\\c"), "'a''b\\c'")
        for value in ['a\nb', 'a\x00b', 'a\rb']:
            with self.assertRaises(ValueError):
                ai_db.quote(value)

    def test_project_paths_cannot_escape(self):
        for name in ['../x', '/tmp/x', 'a/b', 'UPPER', '', 'x' * 41]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                ai_db.project_path(name)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.contexts = contextlib.ExitStack()
        self.addCleanup(self.contexts.close)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        (self.base / 'projects').mkdir()
        self.ca = self.base / 'public-ca.pem'
        self.ca.write_text('PUBLIC CA CERTIFICATE')
        self.account = pwd.getpwuid(os.getuid())
        self.contexts.enter_context(patch.object(ai_db, 'BASE', self.base))
        self.contexts.enter_context(patch.object(ai_db.pwd, 'getpwnam', return_value=self.account))
        self.contexts.enter_context(patch.object(ai_db.sys.stdin, 'isatty', return_value=True))
        self.contexts.enter_context(patch.object(ai_db.getpass, 'getpass',
            return_value='postgres://reader:PRIVATE_PRODUCTION_PASSWORD@db.example/app'))
        self.output = self.contexts.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def add(self, name='example', port=5433):
        ai_db.add(name, port, str(self.ca))
        return self.base / 'projects' / name

    def test_private_storage_and_safe_printed_url(self):
        folder = self.add()
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        for file in folder.iterdir():
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertIn('PRIVATE_PRODUCTION_PASSWORD', (folder / 'pgbouncer.ini').read_text())
        self.assertNotIn('PRIVATE_PRODUCTION_PASSWORD', ai_db.local_url(folder))
        self.assertNotIn('PRIVATE_PRODUCTION_PASSWORD', self.output.getvalue())
        self.assertNotIn('db.example', self.output.getvalue())

    def test_tls_and_local_admin_restrictions(self):
        config = (self.add() / 'pgbouncer.ini').read_text()
        for setting in ['listen_addr = 127.0.0.1', 'unix_socket_dir =\n',
                        'server_tls_sslmode = verify-full', 'admin_users =\n',
                        'stats_users =\n', 'auth_type = scram-sha-256']:
            self.assertIn(setting, config)

    def test_duplicate_project_is_not_overwritten(self):
        folder = self.add()
        original = (folder / 'pgbouncer.ini').read_bytes()
        with self.assertRaises(ValueError):
            self.add()
        self.assertEqual((folder / 'pgbouncer.ini').read_bytes(), original)

    def test_port_conflicts_and_privileged_ports_rejected(self):
        self.add()
        for port in [5433, 80, 65536]:
            with self.subTest(port=port), self.assertRaises(ValueError):
                self.add('another', port)

    def test_local_tokens_are_random_per_project(self):
        first = json.loads((self.add() / 'local.json').read_text())
        second = json.loads((self.add('another', 5434) / 'local.json').read_text())
        self.assertNotEqual(first['token'], second['token'])

    def test_add_requires_interactive_input(self):
        with patch.object(ai_db.sys.stdin, 'isatty', return_value=False):
            with self.assertRaises(ValueError):
                self.add()

    def test_existing_file_is_not_overwritten(self):
        path = self.base / 'existing'
        path.write_text('keep')
        with self.assertRaises(FileExistsError):
            ai_db.private_write(path, 'replace', os.getuid(), os.getgid())
        self.assertEqual(path.read_text(), 'keep')


if __name__ == '__main__':
    unittest.main()
