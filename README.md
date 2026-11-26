# ai-db

A local PostgreSQL proxy launcher for macOS. Paste a production connection URL
privately once, then give your AI agent a localhost URL instead.

```text
Agent / psql → 127.0.0.1:5433 → PgBouncer → PostgreSQL over verified TLS
               local token      real credentials
```

No MCP server, remote server, or hosted service. Uses PgBouncer with a separate
macOS service account so an agent running as your ordinary user cannot read the
proxy's stored production credentials.

**Early-stage software.** This is not an audited security product. Read
[SECURITY.md](SECURITY.md) before connecting it to production. Use a dedicated
restricted read-only database role. The proxy does not reduce that role's grants.

## Install once

Requires macOS, Homebrew, and Apple's command-line tools (`xcode-select --install`
if needed). Install or update PgBouncer to a supported security-patched version.
The launcher uses Apple's `/usr/bin/python3`, not a user-writable Python install.

```sh
brew install pgbouncer
git clone https://github.com/jorenvandeweyer/ai-db.git
cd ai-db

# Review ai_db.py before running it as administrator.
sudo -k /usr/bin/python3 -I "$PWD/ai_db.py" install \
  "$(brew --prefix pgbouncer)/bin/pgbouncer"

alias ai-db='sudo -k /Library/AI-DB/ai-db'
```

Put the alias in your own `~/.zshrc` if you want it in future terminals. You can
also use `sudo -k /Library/AI-DB/ai-db` directly. No passwordless sudo rule is
installed. `sudo -k` with a command bypasses existing cached authorization and
does not update it; you authorize each operation yourself.

The installer creates a hidden, non-login `_aidbproxy` user/group and root-owned
files under `/Library/AI-DB`. It snapshots PgBouncer and its non-system dynamic
libraries into protected storage, rewrites their references, and ad-hoc signs
them. The Homebrew installation remains unchanged. Unsupported dependency layouts
fail installation rather than silently using writable libraries.

## Save a project

Run this in your own Terminal, not through an agent:

```sh
ai-db add myproject
```

Paste the production PostgreSQL URL at the hidden prompt. It is not echoed or
passed as a command argument. The launcher does not put it in shell history.
The URL must contain a username, password, hostname and database.

For another project, choose a different port:

```sh
ai-db add anotherproject --port 5434
```

If your database provider uses its own CA bundle:

```sh
ai-db add myproject --ca /absolute/path/provider-ca.pem
```

Upstream TLS always uses `verify-full`, including when the pasted URL requests
weaker TLS. Known TablePlus display options are ignored. Other connection URL
options are rejected. SSH tunnels, client certificates and multi-host URLs are
outside this initial version's scope.

## Daily use

```sh
ai-db start myproject
```

Copy the printed URL to your agent:

```text
postgresql://agent:LOCAL_TOKEN@127.0.0.1:5433/app
```

Ordinary PostgreSQL clients work. Start is idempotent for a running project.
Starting the proxy does not connect upstream yet: the first real query validates
the database login and TLS certificate.

```sh
ai-db url myproject    # print the local URL again
ai-db stop myproject   # request shutdown after active server work finishes
```

The local token persists per project. It works only through the running local
listener, but anyone on the machine with that token and loopback access can use
the proxy's database permissions while it runs.

## Storage

```text
/Library/AI-DB/
  ai-db                       # protected launcher
  ai-db.py                    # protected Python implementation
  runtime/                    # protected PgBouncer + libraries
  projects/myproject/         # mode 0700, owned by _aidbproxy
    pgbouncer.ini             # real username/password: plaintext, mode 0600
    users.txt                 # separate local client password
    local.json                # local URL details
    ca.pem                    # copied public CA bundle
    pgbouncer.log             # private proxy logs
    pgbouncer.pid
```

These are **filesystem permissions, not encrypted storage or Keychain**. Root
and the service account can read the credentials. Your ordinary account cannot.
Other copies in `.env`, TablePlus/Keychain, backups, transcripts or history are a
separate concern; this tool does not remove or secure them.

## Updates and removal

The protected runtime is a snapshot: `brew upgrade pgbouncer` alone does **not**
update it. This initial version has no automated upgrade or credential-edit flow.

To reinstall, first stop every project's proxy and verify all `_aidbproxy`
processes have exited. Then, as administrator, remove `/Library/AI-DB` and the
`_aidbproxy` user/group using Directory Utility, and run installation again.
Removing the directory deletes every saved project configuration. No database
users or grants are created or removed.

Installation refuses to overwrite an existing directory or service account.
A failed install may leave partial files/accounts: inspect and clean these up
before retrying. Do not delete the account while its processes are running.

## Troubleshooting

Review the private log yourself:

```sh
sudo -k less /Library/AI-DB/projects/myproject/pgbouncer.log
```

Review logs for sensitive information before sharing. Provider-specific CA or
hostname errors appear when a client first connects upstream. No TLS downgrade
is attempted. Each proxy permits five clients, two upstream connections and a
30-second query timeout. These are impact limits, not a SQL authorization policy.

## Development

```sh
python3 -m unittest discover -s tests -v
```

Tests use synthetic credentials and temporary storage; they do not require sudo
or a production database. Full separate-account installation remains a manual
macOS check. See [VALIDATION.md](VALIDATION.md) for validation performed.

## References

- [PgBouncer configuration](https://www.pgbouncer.org/config.html)
- [PgBouncer usage and signals](https://www.pgbouncer.org/usage.html)

MIT license. PgBouncer and its dependencies retain their own licenses; this
repository distributes the launcher, not copies of those binaries.
