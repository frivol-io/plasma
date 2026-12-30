# `awslc`

Vetted-library TLS path for `objstore` remote backends: an `objstore.Transport`
(and an `http.Client`) whose HTTPS handshakes and certificate verification run on
AWS-LC through Blood FFI (`tls.awslc`, pinned prebuilt archives for tier-1 platforms).
Must not depend on plasma packages. Not audited end to end yet — the not-for-production
warning stays until the audit lands; see `docs/internals/design.md`, "Remote storage and TLS".

- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Unit tests sit next to the code (`*_tests.blood` or `test` blocks).
