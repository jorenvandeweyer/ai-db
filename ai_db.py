#!/usr/bin/python3
"""macOS-only local PgBouncer launcher. Install and use from your own Terminal.

Installation creates a non-login service account and a private runtime snapshot.
No sudoers changes, network installation, or database changes are performed.
"""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import signal
import subprocess
import sys
import urllib.parse

BASE = Path('/Library/AI-DB')
ACCOUNT = '_aidbproxy'
ENV = {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': '/var/empty', 'LANG': 'en_US.UTF-8',
       'OPENSSL_CONF': '/dev/null', 'OPENSSL_MODULES': '/Library/AI-DB/runtime/modules'}


def run(args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, env=ENV,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, **kwargs).stdout


def quote(value):
    # PgBouncer's connection-string syntax uses doubled single quotes.
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('Control characters are not supported in connection values.')
    return "'" + value.replace("'", "''") + "'"


def parse_url(raw):
    try:
        u = urllib.parse.urlsplit(raw)
        if u.scheme not in ('postgres', 'postgresql') or not u.hostname:
            raise ValueError()
        if not u.username or u.password is None or not u.path.strip('/') or u.fragment:
            raise ValueError()
        values = dict(host=u.hostname, port=str(u.port or 5432),
                      dbname=urllib.parse.unquote(u.path[1:]),
                      user=urllib.parse.unquote(u.username),
                      password=urllib.parse.unquote(u.password))
        # Do not silently discard real connection options. TablePlus UI metadata
        # is safe to discard; TLS is always independently enforced by this tool.
        ui = {'statusColor', 'env', 'name', 'tLSMode', 'usePrivateKey',
              'safeModeLevel', 'advancedSafeModeLevel', 'driverVersion', 'lazyload'}
        unknown = set(urllib.parse.parse_qs(u.query, keep_blank_values=True)) - ui - {'sslmode'}
        if unknown:
            raise ValueError()
        for v in values.values():
            quote(v)
        return values
    except (ValueError, TypeError):
        raise ValueError('Use a single-host PostgreSQL URL with username, password and database. '
                         'Only sslmode and TablePlus display options are accepted. '
                         'TLS will always use verify-full.') from None


def snapshot_runtime(binary, destination):
    """Copy Mach-O dependency closure, fixing library paths and ad-hoc signatures.

    A user-writable Homebrew runtime would undermine the separate-account boundary.
    Reject unresolved dependencies rather than falling back to Homebrew at runtime.
    """
    binary = Path(binary).resolve(strict=True)
    destination.mkdir(mode=0o755)
    destination.chmod(0o755)
    copied = {}
    executable_rpaths = []

    def rpaths(src):
        output = run(['/usr/bin/otool', '-l', src])
        return re.findall(r'cmd LC_RPATH\s+cmdsize \d+\s+path (.*?) \(offset', output)

    def expand(value, loader):
        return value.replace('@loader_path', str(loader.parent)).replace(
            '@executable_path', str(binary.parent))

    executable_rpaths.extend(rpaths(binary))

    def copy(src):
        src = src.resolve(strict=True)
        if src in copied:
            return copied[src]
        name = ('pgbouncer' if src == binary else
                hashlib.sha256(str(src).encode()).hexdigest()[:12] + '-' + src.name)
        target = destination / name
        copied[src] = target
        shutil.copyfile(src, target)
        target.chmod(0o755)
        output = run(['/usr/bin/otool', '-L', src])
        ids = run(['/usr/bin/otool', '-D', src]).splitlines()[1:]
        for line in output.splitlines()[1:]:
            dep = line.strip().split(' (compatibility version')[0]
            if not dep or dep in ids or dep.startswith(('/usr/lib/', '/System/Library/')):
                continue
            if dep.startswith('@rpath/'):
                suffix = dep[len('@rpath/'):]
                options = [Path(expand(r, src)) / suffix
                           for r in rpaths(src) + executable_rpaths]
                resolved = next((p for p in options if p.exists()), None)
                if resolved is None:
                    raise ValueError('Cannot isolate a runtime dependency; installation stopped.')
            else:
                resolved = Path(expand(dep, src))
                if not resolved.is_absolute():
                    raise ValueError('Unsupported relative runtime dependency.')
            replacement = copy(resolved)
            run(['/usr/bin/install_name_tool', '-change', dep, '@loader_path/' + replacement.name, target])
        if ids:
            run(['/usr/bin/install_name_tool', '-id', '@loader_path/' + target.name, target])
        run(['/usr/bin/codesign', '--force', '--sign', '-', target])
        return target

    (destination / 'modules').mkdir(mode=0o755)
    (destination / 'modules').chmod(0o755)
    result = copy(binary)
    run([result, '-V'])
    return result


def install(binary):
    if BASE.exists():
        raise ValueError('/Library/AI-DB already exists. Installation will not overwrite it.')
    if Path('/Library/AI-DB/ai-db').exists():
        raise ValueError('/Library/AI-DB/ai-db already exists.')
    try:
        pwd.getpwnam(ACCOUNT)
    except KeyError:
        import grp
        occupied = {p.pw_uid for p in pwd.getpwall()} | {g.gr_gid for g in grp.getgrall()}
        uid = next((n for n in range(450, 500) if n not in occupied), None)
        if uid is None:
            raise ValueError('No free service-account UID in 450–499.')
        group = '/Groups/' + ACCOUNT
        run(['/usr/bin/dscl', '.', '-create', group])
        run(['/usr/bin/dscl', '.', '-create', group, 'PrimaryGroupID', str(uid)])
        run(['/usr/bin/dscl', '.', '-create', group, 'Password', '*'])
        node = '/Users/' + ACCOUNT
        run(['/usr/bin/dscl', '.', '-create', node])
        for key, value in [('UniqueID', str(uid)), ('PrimaryGroupID', str(uid)),
                           ('NFSHomeDirectory', '/var/empty'), ('UserShell', '/usr/bin/false'),
                           ('Password', '*'), ('IsHidden', '1'), ('RealName', 'AI DB Proxy')]:
            run(['/usr/bin/dscl', '.', '-create', node, key, value])
    else:
        raise ValueError('Service account already exists; refusing to reuse an unknown account.')
    BASE.mkdir(mode=0o755)
    BASE.chmod(0o755)
    (BASE / 'projects').mkdir(mode=0o711)
    (BASE / 'projects').chmod(0o711)
    snapshot_runtime(binary, BASE / 'runtime')
    shutil.copyfile(Path(__file__).resolve(), BASE / 'ai-db.py')
    (BASE / 'ai-db.py').chmod(0o644)
    wrapper = Path('/Library/AI-DB/ai-db')
    wrapper.write_text('#!/bin/sh\nexec /usr/bin/python3 -I /Library/AI-DB/ai-db.py "$@"\n')
    wrapper.chmod(0o755)
    print('Installed. Next: sudo /Library/AI-DB/ai-db add myproject')


def project_path(name):
    if not re.fullmatch(r'[a-z][a-z0-9_-]{0,39}', name):
        raise ValueError('Project names must start with a lowercase letter and use a-z, 0-9, _ or -.')
    return BASE / 'projects' / name


def private_write(path, text, uid, gid):
    # Project directory is already private. Neither secret nor backup is written elsewhere.
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as f:
        os.fchown(f.fileno(), uid, gid)
        f.write(text)


def add(name, port, ca):
    account = pwd.getpwnam(ACCOUNT)
    folder = project_path(name)
    if folder.exists():
        raise ValueError('Project already exists. Use another name; existing credentials are not overwritten.')
    if not 1024 <= port <= 65535:
        raise ValueError('Use an unprivileged port in 1024–65535.')
    for existing in (BASE / 'projects').glob('*/local.json'):
        if json.loads(existing.read_text())['port'] == port:
            raise ValueError('Another saved project uses that port. Choose --port 5434, etc.')
    if not sys.stdin.isatty():
        raise ValueError('Run add in your own interactive Terminal, not through an agent.')
    values = parse_url(getpass.getpass('Paste production URL (hidden): '))
    ca = Path(ca).resolve(strict=True)
    if not ca.is_file():
        raise ValueError('CA bundle must be a file.')
    folder.mkdir(mode=0o700)
    os.chown(folder, account.pw_uid, account.pw_gid)
    token = secrets.token_hex(24)
    config = ('[databases]\napp = ' + ' '.join(k + '=' + quote(v) for k, v in values.items()) +
              '\n\n[pgbouncer]\nlisten_addr = 127.0.0.1\nlisten_port = ' + str(port) +
              '\nunix_socket_dir =\nauth_type = scram-sha-256\nauth_file = ' + str(folder / 'users.txt') +
              '\nadmin_users =\nstats_users =\npool_mode = session\nmax_client_conn = 5' +
              '\ndefault_pool_size = 2\nmax_db_connections = 2\nquery_timeout = 30' +
              '\nserver_tls_sslmode = verify-full\nserver_tls_ca_file = ' + str(folder / 'ca.pem') +
              '\npidfile = ' + str(folder / 'pgbouncer.pid') +
              '\nlogfile = ' + str(folder / 'pgbouncer.log') + '\n')
    for filename, content in [('pgbouncer.ini', config), ('users.txt', '"agent" "' + token + '"\n'),
                              ('ca.pem', ca.read_text()),
                              ('local.json', json.dumps({'port': port, 'token': token}))]:
        private_write(folder / filename, content, account.pw_uid, account.pw_gid)
    print('Saved. Start with: sudo /Library/AI-DB/ai-db start ' + name)


def local_url(folder):
    meta = json.loads((folder / 'local.json').read_text())
    return 'postgresql://agent:' + meta['token'] + '@127.0.0.1:' + str(meta['port']) + '/app'


def live_pid(folder):
    file = folder / 'pgbouncer.pid'
    if not file.exists():
        return None
    pid = int(file.read_text().strip())
    if pid <= 1:
        raise ValueError('Invalid saved process ID.')
    result = subprocess.run(['/bin/ps', '-p', str(pid), '-o', 'uid=', '-o', 'comm='],
                            capture_output=True, text=True, env=ENV)
    if result.returncode:
        return None
    fields = result.stdout.strip().split(None, 1)
    if len(fields) != 2 or int(fields[0]) != pwd.getpwnam(ACCOUNT).pw_uid or 'pgbouncer' not in fields[1]:
        raise ValueError('Saved process ID does not belong to the expected proxy; refusing to signal it.')
    return pid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='action', required=True)
    p = subs.add_parser('install')
    p.add_argument('binary', help='Absolute path to Homebrew pgbouncer')
    p = subs.add_parser('add')
    p.add_argument('project')
    p.add_argument('--port', type=int, default=5433)
    p.add_argument('--ca', default='/etc/ssl/cert.pem', help='Provider CA bundle, if needed')
    for action in ['start', 'stop', 'url']:
        p = subs.add_parser(action)
        p.add_argument('project')
    args = parser.parse_args()
    if sys.platform != 'darwin' or os.geteuid() != 0:
        raise ValueError('Run on macOS with sudo in your own Terminal.')
    os.umask(0o077)
    if args.action == 'install':
        install(args.binary)
    elif args.action == 'add':
        add(args.project, args.port, args.ca)
    else:
        folder = project_path(args.project)
        if not (folder / 'local.json').exists():
            raise ValueError('Unknown project.')
        if args.action == 'url':
            print(local_url(folder))
        elif args.action == 'stop':
            pid = live_pid(folder)
            if pid:
                os.kill(pid, signal.SIGINT)
            print('Shutdown requested; active server work may finish before exit.')
        else:
            if not live_pid(folder):
                account = pwd.getpwnam(ACCOUNT)
                def drop_privileges():
                    os.setgroups([])
                    os.setgid(account.pw_gid)
                    os.setuid(account.pw_uid)
                try:
                    run([BASE / 'runtime' / 'pgbouncer', '-d', folder / 'pgbouncer.ini'],
                        cwd='/var/empty', preexec_fn=drop_privileges)
                except subprocess.CalledProcessError:
                    raise ValueError('PgBouncer failed to start. Its private log is under ' + str(folder)) from None
            print(local_url(folder))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError):
        # Never print a traceback or subprocess output containing upstream secrets.
        # ValueError text is deliberately authored without including user inputs.
        error = sys.exc_info()[1]
        print(str(error) if isinstance(error, ValueError) else
              'Operation failed. Check account, installation and file permissions in your own Terminal.',
              file=sys.stderr)
        sys.exit(1)
