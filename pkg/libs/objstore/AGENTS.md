# `objstore`

Generic object store abstraction with local, S3, GCS, Azure and HTTP backends. Must not depend on plasma packages; moves to frivol-io/blood-object-store once its API settles. Not for production until Blood's TLS is audited or replaced.

- Tracking epic: Object storage
- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Unit tests sit next to the code (`*_tests.blood` or `test` blocks).
