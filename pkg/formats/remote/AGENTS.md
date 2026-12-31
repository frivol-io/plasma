# `plasma.formats.remote`

Reads Parquet files from an `objstore.ObjectStore` and requests only the ranges it needs. A package of its own, so that `plasma.formats.parquet` needs no network access.

- Tracking epic: Object storage
- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Unit tests sit next to the code (`*_tests.blood` or `test` blocks). `https_tests.blood` starts an HTTPS server in the test.
