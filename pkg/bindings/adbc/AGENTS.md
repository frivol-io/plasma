# `plasma.adbc`

The ADBC driver for Plasma: `libplasma_adbc` exports `AdbcDriverInit`, the entry point the
[ADBC driver manager](https://arrow.apache.org/adbc/) looks up, and wraps the engine through
`plasma.capi` (issue #131).

- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Unit tests sit next to the code (test blocks in `lib.blood`); the end-to-end smoke is
  `scripts/adbc_smoke.py` (the `adbc` pre-push hook).
- `adbc.h` is vendored from apache/arrow-adbc, pinned in `README.md`; update it by replacing the file
  and updating the pin, never by editing it.
- `AdbcDriverInit` must stay exported from the cdylib: it is a `@export` in `lib.blood` that forwards
  to `plasma_adbc_driver_init` in `driver.c` (C symbols are not exported from a Blood cdylib, only
  `@export`/`@c_fn` ones are). `driver.c` may only reference this package's own `plasma_adbc_*` symbols:
  a cdylib links only the root package's exports, so dep symbols like `plasma_sql_open` are not
  linkable from C. The `blood_*` runtime symbols are resolved at runtime with `dlsym` on the
  library's own handle, so the file also links into test binaries.
