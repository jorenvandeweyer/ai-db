# Validation

Checked locally on macOS on 2026-11-26, using Apple's `/usr/bin/python3`:

- 14 unit tests passed: URL decoding/escaping, unsupported option rejection,
  path traversal rejection, hidden interactive input requirement, private file
  permissions, safe local URL output, token generation, and overwrite/port guards.
- One opt-in real-runtime test passed against PgBouncer 1.26.1 compiled in
  temporary storage from its official release source.
- That test copied the binary and non-system library dependency closure, rewrote
  references relative to the protected runtime, ad-hoc signed the files, verified
  that no Homebrew dependency paths remained, and launched the copied PgBouncer.
- It opened an ephemeral loopback listener, parsed the generated configuration
  (including an escaped synthetic upstream password), and verified a PostgreSQL
  client received a SCRAM-SHA-256 authentication challenge.
- The smoke test stopped its process and removed its temporary files. It used
  synthetic credentials only and made no upstream database connection.

Reproduce unit tests:

```sh
python3 -m unittest discover -s tests -v
```

Include the opt-in runtime test on macOS with PgBouncer installed:

```sh
PGBOUNCER_BINARY="$(brew --prefix pgbouncer)/bin/pgbouncer" \
  /usr/bin/python3 -m unittest discover -s tests -v
```

The full privileged installer, service-account creation, launch under that account,
client authentication completion, upstream TLS/database login, and subsequent SQL
queries have **not** been tested end to end. No production database was accessed.
These checks are not a security audit. Manually validate the complete installation
with a disposable restricted database before production use.
