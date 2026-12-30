# `thrift`

Generic Thrift compact protocol codec plus the RPC layer on top of it: message headers and
TFramedTransport framing (`message.blood`) and the `Transport` service with its in-memory
`Transport.Stub` test provider (`transport.blood`). Must not depend on plasma packages; moves to
frivol-io/blood-thrift once its API settles.

- Tracking epic: Format: Parquet
- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Unit tests sit next to the code (`*_tests.blood` or `test` blocks).
