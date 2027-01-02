# `tests/sqllogictest/`

SQL conformance tests in the [sqllogictest](https://sqlite.org/sqllogictest/doc/trunk/about.wiki)
format. Every new SQL feature adds `.test` files here. Imported upstream suites (such as SQLite's)
go in their own subdirectories with their license and source noted in a README — see
[`sqlite/README.md`](sqlite/README.md) for the vendored SQLite suite.

`uv run pytest tests/sqllogictest` checks that all files parse (`test_files_parse.py`), unit-tests
the runner with a fake session (`test_runner.py`), runs the smoke suite end-to-end against the
real engine (`test_smoke_suite.py`), and runs a small green subset of the vendored suite against Plasma
(`test_sqlite_subset.py`). `test_plasma_files.py` runs every `.test` file at the top level and in `connection/`, except that it expects the
files on its `FAILING` list to have a failing record.

## Running files against Plasma

```sh
uv run python tests/sqllogictest/runner.py                  # every .test under this directory
uv run python tests/sqllogictest/runner.py tests/sqllogictest/sqlite   # just the SQLite suite
uv run python tests/sqllogictest/runner.py -v ...           # every record with pass/fail/skip
just slt                                                     # same, via just
```

`runner.py` parses each file into records (`statement`, `query`, `skipif`/`onlyif`,
`hash-threshold`, `halt`) and executes them against Plasma through `plasma.sql`. Because Plasma
only supports SELECT, the runner emulates the catalog in Python: CREATE TABLE / INSERT / UPDATE /
DELETE / DROP / views are rewritten into SELECTs over `pyarrow` tables; triggers, PRAGMAs and
other statements raise `unsupported` and count as failures. `skipif`/`onlyif` compare against the
engine name `plasma`, so `onlyif sqlite` records skip; our own files use `skipif plasma` on records
for features the engine does not have yet — remove the line when the feature lands. The files in
`connection/` run on `plasma.connect` with an empty data directory and nothing emulated: put tests of DDL and DML there. Query results
are compared after the sort mode (`nosort`/`rowsort`/`valuesort`), hash labels and
`N values hashing to <md5>` lines, exactly like the reference harness. The column type string is a
run of letters (`T`/`I`/`R`/`B`) or full words (`text`/`integer`/`real`/`blob`), e.g.
`query IT rowsort` or `query integer text rowsort`; blobs print as `X'<HEX>`. Value formatting
depends on where a file lives: files under `sqlite/` use the reference-harness conventions of the
vendored suite (`NULL`, `%.3f` reals, 32-bit `I`, `(empty)`/`@` for text), Plasma's own files use
the `plasma` profile.

The runner prints every failure with file, line, SQL, expected and actual results (pass
`--verbose`/`-v` to also print passing and skipped records), then a pass rate per directory, and
exits non-zero when any record fails — so the pass rate is visible in CI and in `just slt`
output. `sqlite/README.md` records the last measured numbers.

## Smoke suite

`smoke/basic.test` is the end-to-end smoke file for the SQL slice and must stay green:
`test_smoke_suite.py` runs it against the real engine in CI and fails on any failing record. Fix
records whose expectations are wrong (wrong type string, unsorted `rowsort` values, stale row
counts) instead of weakening them; keep records for unsupported features behind `skipif plasma`.

## Skipping files

`skip.list` (next to this file) lists paths the runner does not execute, one per line with a
`# reason`; an entry ending in `/` skips a whole directory. It currently tracks the upstream
generated bulk directories that are not vendored (see `sqlite/README.md`). To vendor one, narrow
its entry and re-run the runner to triage it.

## Adding tests

Add `.test` files at the top level (or in `smoke/`) for new Plasma features; keep them in the
`plasma` formatting profile. Vendored upstream files stay byte-exact (the prek whitespace hooks
exclude `sqlite/`, like `tests/golden/`) — never edit them; express Plasma-specific expectations
in our own files instead.
