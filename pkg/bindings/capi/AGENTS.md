# `plasma.capi`

Stable C API (libplasma + plasma.h) used by the Python package, the ADBC driver (../adbc) and future R/Node/Java bindings.

- Tracking epic: C API
- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Unit tests sit next to the code (`*_tests.blood` or `test` blocks).
- Changing an `@export` changes the ABI: bump `plasma_abi_version` and `ABI_VERSION` in `python/plasma/_native.py`, and add `abi/v<N>.h` (see `docs/internals/interop.md`).
