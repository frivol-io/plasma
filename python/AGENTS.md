# `python/`: the `blood-plasma` package

- Distribution name `blood-plasma`, import name `plasma` (`import plasma as pm`). Python 3.11+.
- The engine is reached through the C API in `pkg/bindings/capi` (see `docs/internals/design.md`). The C extension targets
  CPython's Limited API (abi3), passes data as Arrow C Data Interface, and releases the GIL
  while the engine runs. Until it exists, this package is pure Python.
- The API is lazy and expression-based (`pm.col("x").sum()`). Every public object needs a docstring with a
  runnable example (`pytest --doctest-modules` runs them).
- Tests: `python -m pytest` from the repository root (config in `pytest.ini`).
