# Security policy

## Supported versions

Plasma is pre-alpha. Only the latest commit on `main` receives fixes.

## Known limitation: TLS

Remote storage (S3, GCS, Azure, HTTPS) uses TLS that is **unaudited and not for production**:
the default path uses Blood's own TLS and cryptography, and the optional aws-lc path
(`pkg/libs/awslc`, selected with `tls: .AwsLc` on the backend config) uses the vetted AWS-LC
library through FFI but is not audited end to end either. Do not use Plasma with sensitive
data or credentials over the network until an audit lands (see
[the design notes](docs/internals/design.md#remote-storage-and-tls)).

## Reporting a vulnerability

Please **do not** open a public issue. Use GitHub's private vulnerability reporting:
**Security → Report a vulnerability** on <https://github.com/frivol-io/plasma/security>.

Include what you found, how to reproduce it, and its impact. We aim to acknowledge reports within
7 days and to agree a disclosure date with you once a fix is ready.
