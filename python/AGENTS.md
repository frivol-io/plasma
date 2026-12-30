# `python/`: the `blood-plasma` package

- Distribution name `blood-plasma`, import name `plasma` (`import plasma as pm`). CPython 3.11+,
  including the free-threaded (no-GIL) builds 3.13t and 3.14t.
- The engine is reached through the C API in `pkg/bindings/capi` (see `docs/internals/design.md`).
  `plasma/_native.py` loads `libplasma` with `ctypes`; call C functions through `_native.call`, which
  raises `EngineError` when the call traps. The C API is safe for concurrent calls from several
  Python threads (per-thread trap records, handles claimed by one thread at a time), so `_native`
  needs no lock; data crosses as Arrow C Data Interface.
- `hatch_build.py` builds `libplasma` into `plasma/_lib/` with `blood build`, so installing the
  package (including `uv sync`) needs `blood` on `PATH`. uv rebuilds it when a `.blood` file changes.
  A wheel is built with `--release --lto full`; the editable install of `uv sync` is not, so it builds faster.
- The API is lazy and expression-based (`pm.col("x").sum()`). Every public object needs a docstring with a
  runnable example (`uv run pytest` runs them as doctests).
- Tests: `uv run pytest` from the repository root (config in `pytest.ini`). Add Python
  dependencies with `uv add --package blood-plasma`, and dev tools with `uv add --group <group>`.
