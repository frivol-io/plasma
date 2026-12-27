# `plasma.exec.scheduler`

Morsel-driven scheduler: worker threads pull morsels from sources and push them through pipelines, one code path for 1 to N cores.

- Tracking epic: Morsel executor
- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Unit tests sit next to the code (`*_tests.blood` or `test` blocks).
