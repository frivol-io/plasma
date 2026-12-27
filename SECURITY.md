# Security policy

## Supported versions

Plasma is pre-alpha. Only the latest commit on `main` receives fixes.

## Known limitation: TLS

Remote storage (S3, GCS, Azure, HTTPS) uses Blood's TLS and cryptography, which are **unaudited
and not for production**. Do not use Plasma with sensitive data or credentials over the network
until Blood's TLS is audited or replaced (see [the design notes](docs/internals/design.md#remote-storage-and-tls)).

## Reporting a vulnerability

Please **do not** open a public issue. Use GitHub's private vulnerability reporting:
**Security → Report a vulnerability** on <https://github.com/frivol-io/plasma/security>.

Include what you found, how to reproduce it, and its impact. We aim to acknowledge reports within
7 days and to agree a disclosure date with you once a fix is ready.
