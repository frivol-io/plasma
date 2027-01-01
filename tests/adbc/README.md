# ADBC validation suite wiring

This directory runs the official [ADBC driver validation suite](https://github.com/adbc-drivers/validation)
against the built `libplasma_adbc`. The suite is not on PyPI, so the just recipe installs it with
`uv --with` from a pinned commit of `adbc-drivers/validation` (the `adbc_validation_pin` variable in
the `justfile`) on Python 3.13 (the suite needs >= 3.13; the repo itself pins 3.11).

- `plasma.py` — the `DriverQuirks` for Plasma: which features the driver has, the `uri` database
  option (from `PLASMA_ADBC_URI`), `$n` bind parameters, and the drop/teardown shims (Plasma has no
  `DROP TABLE`; a table of the `uri` directory is its `.parquet` file, so cleanup removes the file).
- `conftest.py` — provides the `driver`/`driver_path` fixtures the suite expects and re-exports the
  suite's own fixtures. `PLASMA_ADBC_DRIVER` points at the built library.
- `test_query.py`, `test_statement.py`, `test_connection.py`, `test_ingest.py` — subclass the suite's
  test classes for the Plasma quirks.
- `queries/` — driver-specific overrides of the suite's queries, at the same relative path (starts
  empty; the base queries ship inside the pinned suite package).
- `expectations.list` — the expected outcome of every collected test: `<pytest nodeid>
  <pass|fail|skip> # <why>`, like `tests/differential/skip.list`. `scripts/adbc_validation_suite.py`
  fails when reality diverges: a regression (expected pass, did not pass) fails CI, and so does a
  newly-passing test, until the file is regenerated with `just adbc-validation-suite --update`.

Run it with:

```sh
just adbc-validation-suite              # build the driver, run the suite, check expectations.list
just adbc-validation-suite --update     # regenerate expectations.list from a run
```

CI runs the same command in the `adbc-validation` job of `.github/workflows/ci.yml`. The suite is not
part of the default `pytest` run (`pytest.ini` `testpaths` does not include `tests/adbc`) because it
needs the extra `uv --with` packages.
