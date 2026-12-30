# `objstore`

Generic object store abstraction with local, S3, GCS, Azure and HTTP backends. Must not depend on plasma packages; moves to frivol-io/blood-object-store once its API settles. Not for production until the TLS path in use is audited.

- Tracking epic: Object storage
- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Unit tests sit next to the code (`*_tests.blood` or `test` blocks).
- `transport.blood` is the `Transport` seam remote backends send requests through, plus the
  `TlsBackend` enum (`tls` field of `S3Config`, `HttpConfig`, `AzureConfig`): `.Blood` (default)
  or `.AwsLc`. The seam itself does no I/O; whoever provides the `Transport` honors the choice.
- `http_transport.blood` is the `.Blood` transport: `objstore.HttpTransport` runs over an
  `http.Client` (for example `http.Client.Live`, Blood's unaudited TLS).
- The `.AwsLc` transport lives in `pkg/libs/awslc` (`awslc.Transport`, plus the `awslc.S3` /
  `awslc.Azure` / `awslc.Http` wrappers that select on the config's `tls` field). objstore does not
  depend on it; the caller wires it. Both paths keep the not-for-production warning in the
  docstrings and here until audited.
- `http.blood` is the read-only HTTP(S) backend (`objstore.Http` over an `http.Client` from Blood's
  first-party `http` package): `get_range` sends `Range` headers, `get`/`head` use HEAD, a 404
  fails `NotFound`, and multi-range reads go through `get_ranges` in `ranges.blood`, which
  coalesces the ranges into few big requests. Tests run against `http.Client.Stub`.
