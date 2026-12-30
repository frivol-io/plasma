# `plasma.substrait`

Substrait import and export for logical plans: `to_substrait` writes the Substrait protobuf
`Plan` message and `from_substrait` reads it back (`substrait.blood`). See
[`docs/internals/substrait.md`](../../../docs/internals/substrait.md) for the mapping and its limits.

- Tracking epic: Substrait plan interchange (#164)
- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Unit tests sit next to the code (`*_tests.blood` or `test` blocks).
