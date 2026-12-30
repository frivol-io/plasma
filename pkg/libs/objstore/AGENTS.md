# `objstore`

Generic object store abstraction with local, S3, GCS, Azure and HTTP backends. Must not depend on plasma packages; moves to frivol-io/blood-object-store once its API settles. Not for production until Blood's TLS is audited or replaced.

- Tracking epic: Object storage
- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Unit tests sit next to the code (`*_tests.blood` or `test` blocks).
- `http.blood` is the read-only HTTP(S) backend (`objstore.Http` over an `http.Client` from Blood's
  first-party `http` package): `get_range` sends `Range` headers, `get`/`head` use HEAD, a 404
  fails `NotFound`, and multi-range reads go through `get_ranges` in `ranges.blood`, which
  coalesces the ranges into few big requests. Tests run against `http.Client.Stub`. HTTPS uses
  Blood's unaudited TLS, so the not-for-production warning stays in the docstrings and here.
