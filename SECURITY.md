# Security model

## Goal and assumptions

Keep the proxy's stored production credentials inaccessible to an agent running
as the developer's ordinary macOS account. The agent can use the local database
connection but must not have administrator rights, the administrator password,
passwordless sudo, or access to an already elevated shell/session.

The initial installation is a trusted bootstrap: review the source and trust the
Homebrew binary/dependencies being copied. The installer itself requires root.

## Boundaries

- Production credentials are plaintext in service-owned private files (0600)
  inside private project directories (0700), under a root-controlled parent.
- PgBouncer executes as a separate non-login `_aidbproxy` account, never root.
  Supplementary groups are removed before it executes.
- Root-owned executable and dynamic-library copies prevent an ordinary account
  replacing a Homebrew executable/library to steal credentials on the next start.
  Environment variables are not inherited. OpenSSL config/module overrides are
  disabled. Apple's protected Python runs in isolated mode.
- The agent's client authenticates with SCRAM and a random local-only token.
  The upstream uses fixed project credentials, TLS and hostname verification.
- The listener is loopback-only. Unix sockets and PgBouncer admin/stats users are
  disabled. The launcher's privileged operations require manual sudo authorization.

## Not protected

- **Database access through the proxy.** It forwards SQL with the full authority
  of the upstream role. Use a restricted role, not your normal administrator URL.
  A role's read-only default is not a substitute for actual privilege restrictions.
- **Data returned to the agent.** Credentials remaining private does not prevent
  disclosure or export of query results.
- **Existing credential copies.** TablePlus/Keychain, environment files, history,
  backups and old agent chats need their own access controls or credential rotation.
- **Administrator access or proxy/OS vulnerabilities.** This is a normal OS
  account boundary, not a hardened sandbox or an audited isolation system.
- **Other local clients with the token.** Loopback is not per-agent isolation.
  Tokens persist until the saved project configuration is removed/recreated.
- **Automatic maintenance.** The runtime snapshot needs deliberate security
  updates. Homebrew updates do not propagate into it.

All project proxies share the service account. A compromised proxy process may
therefore access other projects' private files; separate accounts per project
would provide a stronger boundary and are outside this initial version.

No real credentials should appear in issues, patches, tests or log attachments.
For a suspected security issue, use a private contact channel on the maintainer's
GitHub profile rather than posting exploitable details or secrets publicly. This
project does not promise a security response SLA.
