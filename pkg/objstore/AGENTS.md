# `objstore`

Generic object store abstraction with local, S3, GCS, Azure and HTTP backends. Must not depend on Plasma packages; to be extracted to frivol-io/blood-object-store. Not for production until TLS is audited.

- Tracking epic: Object storage
- Root rules apply: see [`/AGENTS.md`](../../AGENTS.md), including the Definition of Done.
- Keep this package's public API documented with `///` comments and covered by unit tests next to the code (`*_tests.blood` or `test` blocks).
