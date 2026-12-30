# Differential testing against other engines

Hand-written tests check what we thought to test. Differential testing checks the rest: the same
queries run on Plasma and on an established engine, and the two result sets are compared. A wrong
answer that shows up on only one engine is a bug in that engine — usually ours. This page covers
the harness in `tests/differential/` (issue #17); performance comparison is out of scope here,
see [benchmarks](../benchmarks.md).

## Running it

```sh
uv run python tests/differential/harness.py                  # default corpus, reference engine duckdb
uv run python tests/differential/harness.py tests/sqllogictest   # the vendored suite as well
uv run python tests/differential/harness.py --minimize --json mismatches.json
```

The exit status is 0 when every compared case agrees, 1 when any case mismatches (the report
below is printed), and 2 when the reference engine is unavailable. The default corpus is
`tests/differential/corpus/`, `tests/sqllogictest/smoke/` and the top-level
`tests/sqllogictest/*.test` files, plus the generated query set; pass any paths to run a different
slice (directories are searched recursively for `*.test`).

## What runs, and how both engines see the same data

The sqllogictest corpus is parsed with the runner in `tests/sqllogictest/runner.py`. Because
Plasma only supports SELECT, that runner emulates the catalog: CREATE TABLE / INSERT / UPDATE /
DELETE / views become Python bookkeeping over `pyarrow` tables. The differential harness reuses
that emulation once, and after every statement registers the resulting Arrow tables in the
reference engine (sent as base64 Arrow IPC). Both engines therefore run each query over
byte-identical input data; only query results are compared, never the statements themselves.

The generated corpus (`generated.py`) is a fixed dataset (tables `g` and `h`, 40 and 30 rows with
NULLs) and 29 queries over it — counts, grouped aggregates, joins, set operations, subqueries,
CASE, string and math functions, a window function — built from `random.Random(18)`, the same
seed convention as the fuzz harnesses, so the corpus is identical on every machine.

## The reference engine

DuckDB is the reference engine. It is not a project dependency: the harness spawns

```sh
uv run --with duckdb==2.0.1 python tests/differential/reference_worker.py --engine duckdb
```

and speaks JSON lines with it (ops: `ping`, `reset`, `register`, `unregister`, `query`, `close`;
tables cross as Arrow IPC, result values as tagged cells, see below). When the engine's package is
importable in the current process — for example under `uv run --with duckdb pytest` — the engine
runs in-process instead and no subprocess is spawned. `--engine` selects the engine; add another
one by giving it a package in `ENGINE_PACKAGES` and an engine class in `reference_worker.py`
(`register`/`query`/`version`/`reset`).

## How results are compared

Every result value becomes a `[tag, text]` cell (`wire.encode_value`): `null`, `int`, `float`,
`decimal`, `str`, `bytes`, `date`/`datetime`/`time`. Comparison (`wire.compare_rows`) is:

- order-insensitive: rows match as multisets, so result order never matters;
- type-aware: integers, floats and decimals compare numerically (ints exactly, floats with
  `math.isclose`, rel 1e-9 / abs 1e-12, NaN equal to NaN), `NULL` only equals `NULL`, strings and
  bytes exactly, timestamps by ISO text; a string never equals a number;
- the column count must match.

Two engines both raising an error on a query counts as agreement. Exactly one engine erroring, or
two different result sets, is a mismatch, classified as `plasma-error`, `reference-error` or
`result`.

## The mismatch report and minimization

Each mismatch is printed with its source (`path:line` or `generated:name`), the SQL, and both
engines' rows (or errors), for example:

```
  MISMATCH tests/sqllogictest/smoke/basic.test:174 [query] plasma-error: SqlError: split_part ...
    sql: SELECT replace(b, 'x', 'y'), split_part('a,b,c', ',', a), ... FROM t
    plasma: ERROR SqlError: split_part takes a text, ...
    reference: 3 rows
    ('y', 'a', 1, 120)
    ...
```

`--json out.json` writes the same mismatches machine-readable (query, both results, detail), which
is what a nightly job needs to file them as issues. `--minimize` additionally shrinks each failing
query — greedily dropping lines, then tokens — while the mismatch persists, so the report carries a
minimal reproduction (`minimized:` line) instead of the original query.

## Known differences: the skip list

`tests/differential/skip.list` lists records that are known to differ, one per line as
`path/relative/to/repo:line # reason` or `generated:query-name # reason`; an entry ending in `/`
skips a whole directory. The default run is green with these skipped, so any *new* mismatch makes
the harness exit 1. To triage one: reproduce it by hand (`uv run python tests/differential/harness.py
<path> --minimize`), then either fix Plasma or add the key to `skip.list` with the reason. The
sqllogictest runner's own skip list is merged in for paths under `tests/sqllogictest/`.

## CI

The root `pytest.ini` includes `tests/differential`, so `uv run pytest` runs:

- `test_harness.py` — unit tests of the comparison, classifier, minimizer, skip list and report,
  with fake engines; no reference engine needed;
- `test_differential_smoke.py` — a small live run (the `corpus/` file plus the first 8 generated
  queries, well under 60 s) against DuckDB. It skips when DuckDB is unavailable: neither importable
  in the test environment nor fetchable through `uv run --with duckdb` (for example offline).

The full corpus runs through the harness CLI above, which is the form a nightly job would take
(`--json` plus `--minimize` produce the issue body).
