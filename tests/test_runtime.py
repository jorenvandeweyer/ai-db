"""Opt-in macOS smoke test: PGBOUNCER_BINARY=/path/to/pgbouncer python3 -m unittest discover -s tests -v"""
import contextlib
import io
import os
from pathlib import Path
import pwd
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import ai_db


@unittest.skipUnless(sys.platform == 'darwin' and os.environ.get('PGBOUNCER_BINARY'),
                     'Set PGBOUNCER_BINARY on macOS for the real runtime smoke test')
class RuntimeTests(unittest.TestCase):
    def test_snapshot_starts_and_offers_scram(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            (base / 'projects').mkdir()
            binary = ai_db.snapshot_runtime(os.environ['PGBOUNCER_BINARY'], base / 'runtime')
            for file in binary.parent.iterdir():
                if file.is_file():
                    deps = ai_db.run(['/usr/bin/otool', '-L', file])
                    self.assertNotIn('/opt/homebrew', deps)
                    self.assertNotIn('/usr/local/opt', deps)
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', 0))
                port = probe.getsockname()[1]
            account = pwd.getpwuid(os.getuid())
            with patch.object(ai_db, 'BASE', base), \
                 patch.object(ai_db.pwd, 'getpwnam', return_value=account), \
                 patch.object(ai_db.sys.stdin, 'isatty', return_value=True), \
                 patch.object(ai_db.getpass, 'getpass',
                              return_value='postgres://reader:synthetic%27password@127.0.0.1:9/db'), \
                 contextlib.redirect_stdout(io.StringIO()):
                ai_db.add('smoke', port, '/etc/ssl/cert.pem')
            process = subprocess.Popen([str(binary), str(base / 'projects/smoke/pgbouncer.ini')],
                                       env=ai_db.ENV, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
            try:
                deadline = time.monotonic() + 5
                while True:
                    self.assertIsNone(process.poll(), 'PgBouncer exited before accepting clients')
                    try:
                        connection = socket.create_connection(('127.0.0.1', port), timeout=1)
                        break
                    except ConnectionRefusedError:
                        if time.monotonic() >= deadline:
                            self.fail('PgBouncer did not start within five seconds')
                        time.sleep(0.05)
                with connection:
                    data = struct.pack('!I', 196608) + b'user\0agent\0database\0app\0\0'
                    connection.sendall(struct.pack('!I', len(data) + 4) + data)
                    def receive(size):
                        result = b''
                        while len(result) < size:
                            part = connection.recv(size - len(result))
                            if not part:
                                self.fail('Unexpected end of PostgreSQL handshake')
                            result += part
                        return result
                    self.assertEqual(receive(1), b'R')
                    size = struct.unpack('!I', receive(4))[0]
                    message = receive(size - 4)
                    self.assertEqual(struct.unpack('!I', message[:4])[0], 10)
                    self.assertIn(b'SCRAM-SHA-256', message)
            finally:
                process.kill()
                process.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
