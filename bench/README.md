# Benchmarks

Plasma is measured against other leading engines on the same machine, with the same data and settings.

| Suite | Scale | Status |
|---|---|---|
| Micro-benchmarks (`bench_*` in `pkg/**`) | n/a | `blood bench` |
| [TPC-H](#tpc-h) | SF1, SF10, SF100 | all 22 queries give the right answer at SF1, also under a 64 MiB limit |
| [Scaling](#scaling) | 8M rows, made in memory | runs; one worker against all cores |
| [ClickBench](#clickbench) | 1M rows by default, up to 100M | 42 of 43 queries run |
| [H2O db-benchmark](#h2o-db-benchmark) (groupby, join) | 0.5 GB, 5 GB, 50 GB | 13 of 15 questions give the right answer at 0.5 GB; 6 and 9 need functions Plasma lacks |
| [Out-of-core](#out-of-core) | 1M rows by default, multi-GB with more | sort, join and group-by workloads run under a memory limit below the data size, spilling |
| [Streaming](#streaming) | TPC-H SF1 by default, any scale | Plasma, DuckDB (`SET memory_limit`) and Polars (`engine="streaming"`) run the same queries under one memory limit, with peak memory per engine |
| [Real-world data sets](#real-world-data-sets) | the example bundle has 200k rows; any local bundle | 6 of 6 example queries give the right answer |
| [Other engines](#other-engines) | the same data as above | DuckDB and Polars run the same TPC-H and ClickBench queries |

## TPC-H

You need [uv](https://docs.astral.sh/uv/) and the Blood compiler.

```sh
uv run --script bench/tpch/prepare.py --scale 1   # data, queries and answers in bench/data/tpch/sf1
bench/tpch/run.py --scale 1                       # run, check and time the 22 queries
```

Add `--format csv` to both for CSV files; the default is Parquet. `--scale` can be any scale factor, such
as 0.01 for a quick check, or 10 and 100. `run.py --queries 1,6` runs only those two, and
`run.py --help` lists the other options.

`run.py` prints the machine, OS, Plasma commit and scale above the results, so copy its whole output
when you share numbers. Each query runs once as a warm-up and then five times. The tables stay in their files,
as in reference benchmarks: each run reads what it needs from them, so the times cover everything from the
SQL text and the files to the result. SF10 and SF100 have not been run yet.

**Under a memory limit.** `run.py --memory-limit 64MiB` runs each query under that limit, and spills to disk what
does not fit in it. At SF1 (350 MB of Parquet files) all 22 queries give the right answer under 64 MiB. The
peak memory footprint of the whole process (`/usr/bin/time -l`, the Apple M4 above), in MiB:

| Workers | Highest queries | All others |
|---|---|---|
| 1 | 21: 68, 9: 66, 18: 66, 5: 65, 17: 61 | 36 or less |
| 10 | 17: 112, 18: 106, 21: 87, 9: 73, 5: 68 | not measured |

With many workers the process holds more than the limit; #429 tracks that. On macOS the peak RSS that `run.py`
prints is much higher than the footprint, because it also counts memory that was freed.

**Checks.** Every run is compared with the expected answer, including the warm-up:

- Exact numbers, dates and texts must be equal. Averages and ratios may differ by one in the last digit that
  Plasma prints. This is stricter than the TPC-H specification.
- Rows must come in the order that `ORDER BY` asks for. Rows that tie may come in any order.
- A query that Plasma refuses is `failed` and a wrong result is `WRONG`. Both get a line with the reason, and
  `run.py` then exits with 1.

**Join order.** With Parquet, Plasma orders joins by the statistics in the files. CSV has none, so there tables are
joined as written. Median in ms at SF1 before and after join ordering (#63). Two medians are from two rounds that
alternated between both. The machine is a 4-core 2.3 GHz Xeon that other work shared, so only large differences
mean something:

| Query | As written | Ordered | Order, from the first join |
|---|---|---|---|
| 3 | 559, 1059 | 392, 372 | `orders`, `customer`, then `lineitem` |
| 5 | 1297, 2376 | 843, 723 | `lineitem` with `orders`, `supplier` with `nation` and `region`, then both, then `customer` |
| 10 | 1080, 1606 | 858, 1103 | `customer`, `orders`, `nation`, then `lineitem` |
| 8, without its subquery | 79046 (one run) | 1162 | starts with `lineitem` |
| 9, without its subquery | 31356, 38714 | 1945, 2375 | `lineitem`, `part`, `partsupp`, `orders`, then `supplier` with `nation` |

As written, 8 and 9 compare every `part` with every `supplier`. They were measured without their subquery because
Plasma did not have `EXTRACT` yet. There is no TPC-DS suite yet, so its join orders have not been checked.

**Sources.** `prepare.py` downloads two pinned tools into uv's cache. Neither is a dependency of
Plasma, and git ignores everything they write to `bench/data`:

| What | From |
|---|---|
| Data | [tpchgen-cli](https://pypi.org/project/tpchgen-cli/) 4.0.0 |
| Queries, with the validation parameters of the specification | the `tpch` extension of [DuckDB](https://duckdb.org) 2.0.1 |
| Answers for SF 0.01, 0.1 and 1 | the same extension |
| Answers for any other scale | computed by DuckDB from the same data files |

The query texts and answers are not in this repository, because their terms have not been checked. These runs are
not audited TPC results.

### In CI

The `bench-tpch` workflow (`.github/workflows/bench-tpch.yml`) runs this suite on quiet, GitHub-hosted
`ubuntu-24.04` runners instead of a shared dev PC (#13, #544, #154):

- **On a pull request with the `ci:bench` label** (and on every push to `main`, and nightly at 03:17 UTC):
  SF1 with the release build (`--release --lto full`), median of `--runs 5` after one warm-up. All 22 answers must
  be right (`run.py` exits 1 otherwise, so the job fails). The workflow worktrees the PR's base SHA, runs the same
  suite on it on the same runner, and `bench/tpch/ci.py` compares the two runs directly and posts a PR comment with
  per-query times and % vs base. **The job fails when the total SF1 time regresses more than 5% vs the base run**
  (the rule in `bench/AGENTS.md`); a single query above 1.5x is only flagged in the
  comment. A maintainer can still merge with the `perf:accepted` label and a reason. If the base run is unavailable
  (it failed to build or run), the gate falls back to the committed baseline in `bench/results/tpch/` and does not
  gate at all when that is missing too.
- **Nightly on `main` only**: SF10 as well, too slow for every PR. No gate, no comment.
- Reference engines are **not** re-run in CI: their numbers are pinned in `bench/results/tpch/references-ci-ubuntu-sf1.json` (SF1 on the ubuntu-24.04 runner, saved from the last `tpch-references` job before it was removed) and `references-apple-m4-sf10.json` (SF10 on the dev machine). PR tables use `bench/results/pr_table.py` with those files.
- The SF1 data generation (`prepare.py`, under 2 minutes) is cached with `actions/cache`; SF10 is several GB of
  Parquet and is generated fresh.
- Nothing is committed from CI. On `main`, the run's JSON record (`plasma-sf1-<timestamp>.json`, written by
  `bench/tpch/ci.py`) and the raw Markdown are uploaded as workflow artifacts and printed in the log. Committed
  baselines under `bench/results/tpch/` are now only a fallback for the per-PR gate (used when the same-runner
  base run is unavailable) and the record nightly runs compare against; a maintainer can still commit a run
  record there to refresh that fallback.

Reading a CI result: open the PR comment (or the artifact's `ci-sf1-run.md` for the raw table with machine, OS,
commit and peak memory above it, as above). The comment's table has the base median, the run's median, the delta in
%, the ratio and the flagged queries; the total row is what the 5% gate uses. `tests/bench/test_ci.py` covers the
comparison, the gate and the comment.

## Scaling

`bench/scaling` times SQL workloads on one worker and on all cores, so a path that does not use every core
shows up as a low speedup. It needs no files: it makes a `facts` table (8,388,608 rows by default) and a
`dims` table with a row per distinct key in memory, and that time is not part of the results.

```sh
bench/scaling/run.py              # or: just bench-scaling
bench/scaling/run.py --rows 1000000 --workers 4
```

`--workers` is the count compared with one; 0, the default, uses every core and `PLASMA_MAX_THREADS` caps it.
Every workload must return as many rows on all cores as on one worker. The output ends with the SQL of each
workload. On an Apple M4 (4 performance and 6 efficiency cores), macOS 15, at commit `18e772c`, median of 3, ms:

| Workload | Rows out | 1 worker | 10 workers | Speedup |
|---|---|---|---|---|
| Filter and sum | 1 | 42.1 | 8.8 | 4.7× |
| GROUP BY, 1,000 keys | 1000 | 173.5 | 32.2 | 5.3× |
| GROUP BY, 1M keys | 1045963 | 723.7 | 157.2 | 4.6× |
| COUNT(DISTINCT), 1M keys | 1045963 | 1514.3 | 351.0 | 4.3× |
| Hash join, 1M build rows | 1 | 1364.1 | 263.8 | 5.1× |
| ORDER BY | 8388608 | 3929.8 | 3312.2 | 1.1× |
| ORDER BY, after #290 | 8388608 | 4055.9 | 660.1 | 6.1× |
| ORDER BY with LIMIT | 100 | 218.0 | 44.7 | 4.8× |

Until #290, one worker merged all sorted runs of a full `ORDER BY`.

## ClickBench

[ClickBench](https://github.com/ClickHouse/ClickBench) runs 43 queries on `hits`, one table of 100M rows
and 105 columns of web analytics. You need [uv](https://docs.astral.sh/uv/) and the Blood compiler.

```sh
uv run --script bench/clickbench/run.py               # or: just bench-clickbench
uv run --script bench/clickbench/run.py --files 10    # 10M rows
uv run --script bench/clickbench/run.py --single      # all 100M rows, from one 14 GB file
```

`run.py` downloads the Parquet files that ClickBench publishes into `bench/data/clickbench`, which git ignores,
and keeps them for the next run. The default is the first of the 100 files of 1M rows (117 MB); `--files` takes
up to 100 of them, and `--single` the whole dataset as the single `hits.parquet` that ClickBench's Parquet entries
read. `--queries 1,3,6` runs only those, and `run.py --help` lists the other options.

As in ClickBench, each query runs 3 times, in a new process for each query, and each run reads the files. Unless
`--drop-caches` clears the file cache of the OS before each query (it needs `sudo`), the first run is not a cold
run. `run.py` prints the machine, OS, Plasma commit and data above the times, and saves them as JSON in
`bench/results/clickbench`, in ClickBench's result format with Plasma's details, and for each query the number of
rows, the first 100 rows and the error of a query that failed. ClickBench has no expected answers, so the rows are
there to compare by hand or with other engines; the counts of queries 2, 5, 6 and 21 on the first file were checked
against those of pyarrow.

**The `hits` table.** `run.py` also downloads the queries of ClickBench to `bench/data/clickbench/queries.sql` and
runs them unchanged. Like the `CREATE VIEW` of ClickBench's Parquet entries, the harness puts a `WITH hits AS (...)`
in front of each query that reads the table and gives the columns the names and types of the original table:

- The column names are in lower case, since unquoted names such as `UserID` fold to lower case.
- Texts are stored as bytes without a UTF-8 annotation, so they are read as `bytea` and converted with
  `convert_from(column, 'UTF8')`.
- `EventDate` is stored as days since 1970 and becomes `DATE '1970-01-01' + EventDate`; `EventTime` is stored as
  seconds and becomes `TIMESTAMP '1970-01-01 00:00:00' + make_interval(0, 0, 0, 0, 0, 0, EventTime)`.

The harness registers the files with `--files` as one table (`Tables.add_parquet_files`), so the scans read them as a
single source — one stream of row groups across the files, with the footers of all of them for the row count and
the bounds — and the queries go straight at `hits` instead of joining the files with `UNION ALL` (#500).

**Results.** On an Apple M4 (4 performance and 6 efficiency cores, 16 GiB), macOS 15, Plasma at `bb55715`, on the
default first file of 1M rows with every core, 42 of the 43 queries run. Their first runs take 3.0 s together, and
so do their fastest runs. The slowest are 24 (`SELECT *` with `ORDER BY`, 0.35 s), 40 (0.23 s), 23 (0.19 s) and
21 (0.18 s); 28 take under 0.05 s. With the first 2 files, the first runs take 7.5 s together. The full
dataset has not been run yet.

**Failures.** Query 29 groups by `REGEXP_REPLACE(Referer, ...)` and fails with `key column 0 is Utf8, expected
Utf8View`: the function returns a text array of another layout than the one the hash aggregate expects. Selecting
the same expression without `GROUP BY` works.

**Sources.** The queries are
[`clickhouse/queries.sql`](https://github.com/ClickHouse/ClickBench/blob/33f74b7ddde8b9acfa6fdb398f2dd092b8d008d5/clickhouse/queries.sql)
in ClickBench at commit `33f74b7`, and the data is ClickBench's, from `datasets.clickhouse.com`. The query texts are
not in this repository, because their terms have not been checked. These are not official ClickBench results.

## H2O db-benchmark

`bench/h2o` runs the group-by questions (1 to 10) and join questions (1 to 5) of the
[H2O db-benchmark](https://h2oai.github.io/db-benchmark/) and checks every answer. You need
[uv](https://docs.astral.sh/uv/) and the Blood compiler.

```sh
uv run --script bench/h2o/prepare.py   # data and answer checks in bench/data/h2o
bench/h2o/run.py                       # run, check and time the 15 questions
just bench-h2o                         # both; just bench-h2o 5GB for another size
```

`--size` picks 0.5GB (10 million rows, the default), 5GB (100 million) or 50GB (1 billion), named like the
benchmark after the size of the group-by CSV file. `prepare.py` keeps all rows in memory and computes the checks
from them. At 0.5GB it needs up to 2.3 GiB, and that grows with the rows, so 5GB and 50GB need machines with
10 and 100 times as much. Both scripts take `--task groupby` or `--task join`, and the other data sets of the
benchmark with `--groups 1e1` or `2e0`, `--nas 5` and `--sorted`.
`run.py --questions 1,3` runs only those two, and `run.py --help` lists the other options.

**Data.** `prepare.py` ports the benchmark's R generators (`_data/groupby-datagen.R` and
`_data/join-datagen.R`) to NumPy with the same seed, 108. The numbers come out different, because R and NumPy
draw them differently, but the columns, their distributions, the keys that join and those that do not, the
missing values and the sorting are the same. Each data set has its own folder named as in the benchmark, such
as `G1_1e7_1e2_0_0` with `x.csv`, and `J1_1e7_NA_0_0` with `x.csv`, `small.csv`, `medium.csv` and
`big.csv`. Like the benchmark, it writes CSV; `--format parquet` on both scripts writes and reads Parquet.

**Runs.** As in the benchmark, the tables are loaded into memory first, and that time is not part of the
results. Each question then runs twice, and both times are recorded. `run.py --source files` leaves the tables
in their files and reads them in every run, as the TPC-H runs do. The SQL of each question is the one of the
benchmark's SQL solutions, in `bench/h2o/questions.blood`.

**Checks.** The benchmark compares solutions by the number of rows of each answer and the sums of its
measure columns. `prepare.py` computes them from the data it made, with PyArrow and NumPy, and `run.py` checks
every run against them: the rows and columns must be equal, and the sums may differ in the seventh significant
digit, because the order of the additions changes them. A question that Plasma refuses is `failed` and a wrong
answer is `WRONG`; both get a line with the reason, and `run.py` then exits with 1.

**Results.** `run.py` prints the machine, OS, Plasma commit and data above the results. It also writes that
whole output to `bench/results/h2o/<date>-<time>-<size>.md`, and adds one line per run to
`bench/results/h2o/time.csv`, with the time, rows, columns and sums of the answer and the machine and versions,
like the `time.csv` of the benchmark. Git ignores `bench/results`, except the renderer and the committed
example in `bench/results/example/`.

## Out-of-core

`bench/outofcore` runs the workload shapes that must spill when the data is larger than the memory
budget — a full sort, a top-k, a hash join, join-then-group and group-bys with few and many groups —
and records for every run the wall time, the bytes written to spill files and the peak memory of the
process. You need [uv](https://docs.astral.sh/uv/) and the Blood compiler.

```sh
uv run --script bench/outofcore/prepare.py --rows 1000000   # data and answer checks in bench/data/outofcore
bench/outofcore/run.py --rows 1000000 --memory-limit 64MiB  # run, check and time the 8 workloads
just bench-outofcore                                          # the same
```

`run.py` makes the data with `prepare.py` when its folder is missing. `--rows` is the size of the
`events` fact table and the default of 1M rows is small enough for a smoke run; `--rows 100000000`
with `--memory-limit 64MiB` is a multi-GB run that forces spilling. The other scale knobs are
`--items` (rows of the dimension), `--parts` (Parquet files of `events`), `--row-group-rows`,
`--format csv` (one CSV file per table instead of Parquet parts) and on `run.py` `--queries 1,3,5`,
`--runs`, `--workers`, `--morsel-rows` and `--build debug` for a binary that builds faster. `run.py
--help` lists them all.

The workloads are in `bench/outofcore/queries.blood`: workload 1 sorts all rows by `amount`, 2 takes
the top 1000, 3 hash-joins `events` with `items`, 4 joins and groups by category, 5 groups by user
(a group per ten rows), 6 by region and device, 7 filters and aggregates, 8 counts distinct users.
Each runs once as a warm-up and then `--runs` times under `--memory-limit` (the default 64MiB), and
every run is checked.

**Checks.** `prepare.py` computes `answers.txt` with DuckDB over the generated files: the rows and
columns of each answer and the sums of its measure columns. The runner compares them like the H2O
suite does; sums may differ in the seventh significant digit. A workload that Plasma refuses is
`failed` and a wrong answer is `wrong`; both get a line with the reason and `run.py` exits with 1.

**Results.** `run.py` prints the machine, OS, Plasma commit, compiler, data, runs and memory limit
above a Markdown table with the median, fastest and slowest run, the spilled MiB and the rows of
every workload, plus the peak memory of the whole process (`/usr/bin/time`'s `ru_maxrss`). It saves a
JSON record with the same numbers and provenance to `bench/results/outofcore/outofcore-<date>-<time>.json`:

```json
{
  "suite": "outofcore", "version": 1, "date": "...", "machine": "...", "os": "...", "plasma": "...",
  "compiler": "...", "build": "--release --lto full",
  "data": {"folder": "bench/data/outofcore/rows-1000000-parquet", "rows": 1000000, "items": 100000,
           "parts": 8, "row_group_rows": 65536, "format": "parquet"},
  "runs": 3, "warmup": 1, "workers": "0", "memory_limit": "64MiB", "morsel_rows": "0",
  "peak_rss_bytes": 123456789,
  "queries": [{"query": 1, "name": "Sort all rows by amount", "result": "ok", "note": "",
               "nanoseconds": [8600000], "spilled_bytes": [52000000], "rows": 1000000, "columns": 3,
               "median_ns": 8600000, "spilled_max_bytes": 52000000}]
}
```

The spill bytes are the ones `EXPLAIN ANALYZE` reports (`spilled_bytes` in its `execution` field),
read from the same counter of the run. A workload whose single largest reservation does not fit in
the limit fails with a message that says how much more it needs, instead of spilling — with the
default morsel size that only happens when one morsel or row group alone is bigger than the limit,
so at real scale (multi-GB data, 64MiB) the sorts spill, as the TPC-H runs under 64 MiB above show.

**Smoke test.** `tests/bench/test_outofcore.py` makes a small data set, runs the join and the
many-group group-by under 512KiB and checks that they give the right answer, spill, and are recorded
as JSON:

```sh
uv run --no-sync pytest tests/bench/test_outofcore.py -q
```

## Streaming

`bench/streaming` runs the TPC-H queries under a memory limit too small to hold the data, on Plasma
and on the reference engines in their streaming modes, so their out-of-core behaviour can be compared
on the same machine, data and queries. Plasma runs its own TPC-H binary with `--memory-limit` (it
spills what does not fit), DuckDB runs with `SET memory_limit` (it spills to disk past the limit) and
Polars runs with `collect(engine="streaming")` (it processes the data in morsels instead of
materializing it, so it needs no explicit limit). You need [uv](https://docs.astral.sh/uv/) and the
Blood compiler.

```sh
uv run --script bench/tpch/prepare.py --scale 1   # data, queries and answers in bench/data/tpch/sf1
bench/streaming/run.py --scale 1 --memory-limit 64MiB  # run all three engines, print the table
```

`run.py --queries 1,6` runs only those two, `--engines duckdb` runs only one reference engine,
`--runs` sets the timed runs per query (3 by default, after one warm-up), `--workers` caps Plasma's
worker threads, and `--build debug` builds the Plasma binary without `--release --lto full`.
`run.py --help` lists them all.

Every engine runs in its own process, so the peak memory of each (`os.wait4`'s `ru_maxrss`) is
recorded next to its times — this is the number that shows whether an engine actually stayed under
the limit. The query texts, data files, run protocol and answer checks are the ones of the TPC-H and
compare suites, so `ok` and `WRONG` mean the same here as there. The exit code is 1 when any engine
gave a wrong answer or failed a query.

**Results.** `run.py` prints the machine, OS, Plasma commit, data, runs and memory limit above a
Markdown table with one median column per engine, then a table of the engine versions, their
streaming settings and their peak memory in MiB. It saves a JSON record with the same numbers and
provenance to `bench/results/streaming/streaming-<date>-<time>.json`:

```json
{
  "suite": "streaming", "version": 1, "date": "...", "machine": "...", "os": "...", "plasma": "...",
  "compiler": "...", "build": "--release --lto full",
  "engines": {"duckdb": {"version": "2.0.1", "settings": "memory_limit=64.0 MiB, 8 threads"},
              "polars": {"version": "2.2.0", "settings": "engine=streaming, 8 threads"}},
  "data": {"scale": "1", "format": "parquet", "folder": "bench/data/tpch/sf1"},
  "runs": 3, "warmup": 1, "workers": "0", "memory_limit": "64MiB",
  "peak_rss_bytes": {"plasma": 123456789, "duckdb": 234567890, "polars": 345678901},
  "queries": [{"query": 1, "engines": {
    "plasma": {"result": "ok", "note": "", "rows": 4, "median_ns": 1500000000,
               "fastest_ns": 1400000000, "slowest_ns": 1600000000},
    "duckdb": {"result": "ok", "note": "", "rows": 4, "nanoseconds": [1000000000, 2000000000],
               "median_ns": 1500000000, "fastest_ns": 1000000000, "slowest_ns": 2000000000},
    "polars": {"result": "ok", "note": "", "rows": 4, "nanoseconds": [3000000000, 4000000000],
               "median_ns": 3500000000, "fastest_ns": 3000000000, "slowest_ns": 4000000000}}}]
}
```

Plasma's entry has no `nanoseconds` array: its binary prints the median, fastest and slowest run of
each query as a Markdown table, which the runner parses, rather than one JSON line per run like the
out-of-core binary does. The reference engines emit JSON lines from
`bench/streaming/engine_runner.py`, so their individual run times are recorded.

**Smoke test.** `tests/bench/test_streaming.py` runs queries 1 and 6 at scale factor 0.01 under a
16 MiB limit on all three engines and checks the answers and the JSON record:

```sh
uv run --no-sync pytest tests/bench/test_streaming.py -q
```

## Real-world data sets

`bench/realworld` runs a *bundle* of a public data set: a folder with a `tables.txt`, `queries/NN.sql`
and optional `answers/NN.txt`. It ships with a small example bundle, a TPC-DS-style star schema
(`sales` in several Parquet files, plus `items`, `customers`, `stores` and `date_dim`) with six
analytical queries in TPC-DS style — star joins, a rollup, a top-k, a filtered join, a range aggregate
and a distinct count:

```sh
uv run --script bench/realworld/prepare.py   # the example bundle in bench/data/realworld/example
bench/realworld/run.py                         # run, check and time its queries
just bench-realworld                           # the same; --rows 2000000 for a bigger one
```

`run.py --bundle /path/to/bundle` runs any other local bundle, with `--queries 1,3`, `--runs`,
`--workers`, `--memory-limit 4GiB`, `--morsel-rows` and `--build debug` as above. It prints a Markdown
table and saves a JSON record with the same fields as the out-of-core suite to
`bench/results/realworld/realworld-<date>-<time>.json`.

**Bundle format.** `tables.txt` has one `name<TAB>kind<TAB>path` per line (`#` starts a comment); paths
are relative to the bundle folder unless absolute:

| Kind | Path | How it is read |
|---|---|---|
| `file` | one file | Parquet or CSV, by its extension |
| `glob` | a glob | the Parquet files it matches, as one table |
| `delta` | a Delta table folder | through its `_delta_log`, data files scanned as Parquet |
| `iceberg` | an Iceberg table folder | through its `metadata`, data files scanned as Parquet |

`queries/NN.sql` are the queries; `answers/NN.txt`, when there, holds the expected answer in the
TPC-H format: a header line, then one line per row, `|` between the cells, empty for null. A query whose
SQL has `ORDER BY` must come in that order; any other may come in any order. Numbers may differ in
the last digits. A query without an answer file is timed and marked `unchecked`.

**Pointing at local copies of public data sets.** Any data set in the shape above works:

- **TPC-DS**: run `dsdgen`, convert the `.dat` tables to Parquet (DuckDB's `COPY` does it), and write a
  bundle with a `tables.txt`, the queries of the TPC-DS kit with their substitutions filled in, and
  answers computed by DuckDB over the files — exactly what `bench/realworld/prepare.py` does for the
  example bundle.
- **ClickBench**: `hits<TAB>glob<TAB>/path/to/hits_*.parquet` plus the 43 queries that
  `bench/clickbench/run.py` downloads to `bench/data/clickbench/queries.sql` (bench/clickbench runs
  them with the `hits` view and its types).
- **TPC-H**: a `file` entry per table of `bench/data/tpch/sf1`, with the queries and answers of that
  folder, which `bench/tpch/run.py` already runs.
- **Delta Lake and Iceberg**: a `delta` or `iceberg` entry pointing at the table folder. Local
  folders work today, read through the formats layer in `pkg/formats`. Tables with deletion vectors
  or delete files are refused with a message, because the raw data files would still hold the deleted
  rows; compact them first, or point at a Parquet export. For tables on object storage, the formats
  layer reads them through the `objstore` S3, Azure and HTTP layers — see
  [the storage docs](https://frivol-io.github.io/plasma/formats/storage.html); note that Blood's TLS is
  unaudited, so that is not for production yet. Until then, export the table to Parquet locally
  (`pm.scan_delta(path).collect()` from Python, or a `COPY`) and use a `glob` entry.

**Smoke test.** `tests/bench/test_realworld.py` makes the example bundle, runs two queries and checks
the answers and the JSON record:

```sh
uv run --no-sync pytest tests/bench/test_realworld.py -q
```

## Other engines

`bench/compare/run.py` runs the same suites on other engines, so that Plasma's numbers have their comparison
next to them on the same machine. One command prints the comparison table:

```sh
uv run --script bench/compare/run.py                    # or: just bench-compare; TPC-H at SF1 on DuckDB and Polars
uv run --script bench/compare/run.py --suite clickbench # the 43 ClickBench queries on the first 1M-row file
```

It needs no Blood compiler, only uv: the engines are Python packages pinned in the script's header, DuckDB 2.0.1
(the version the TPC-H answers come from) and Polars 2.2.0. `--engines duckdb` runs only one of them, and
`run.py --help` lists the other options (`--scale`, `--format`, `--queries`, `--runs`, `--files`, `--single`).

**What runs.** The query texts, the data files and the run protocol are the ones of the Plasma runs. TPC-H reads
`bench/data/tpch/sf*/queries` and checks every run against the answers of `sf*/answers`, with one warm-up and then
`--runs` timed runs (5 by default). ClickBench reads the same `bench/data/clickbench/queries.sql` that
`bench/clickbench/run.py` downloads, with `--runs` runs (3 by default) and no warm-up, as in ClickBench, and the
`hits` view gives the columns the same names and types as the one Plasma's runner makes. Every run reads what it
needs from the data files. A query an engine cannot run is `failed`, a wrong TPC-H answer is `WRONG`, and the exit
code is 1 then, as in the Plasma runs.

**Output.** Above the tables, the date, machine, OS, the Plasma commit for reference, the engine versions and their
settings (threads), the data and the runs are printed, as the rules at the end of this file require. The first
table has one median column per engine; below it, every engine gets a table in the same format as Plasma's own
tables, so the three can be read side by side. The whole output and a JSON record with the same numbers are saved
to `bench/results/<suite>/compare-*.md` and `compare-*.json`, which git ignores. Copy the whole output when you
share numbers. At SF1 all 22 TPC-H queries give the right answer on both engines, and on the first ClickBench
file all 43 queries run on both. Those records are what the [results page](#results-page) below renders.

**Smoke test.** `tests/bench/test_compare.py` runs the runner on a tiny TPC-H data set (SF 0.01, made by
`bench/tpch/prepare.py`) and checks that it produces a table for both engines. The `bench` workflow runs it
whenever the benchmarks run:

```sh
uv run --no-sync pytest tests/bench/test_compare.py -q
```

## PR performance table

A performance PR gets one table in its body: DuckDB, Polars, `main` and the change, per query and in total.
The other engines are not re-run for every PR — their numbers are pinned in
`bench/results/tpch/references-apple-m4-sf10.json`, recorded on the dev machine (Apple M4) with
`bench/compare/run.py --scale 10`. Only the two Plasma runs are measured, on `main` and on the branch:

```sh
uv run --script bench/tpch/run.py --scale 10 | tee /tmp/main-sf10.md
# ... build and run the branch ...
uv run --script bench/tpch/run.py --scale 10 | tee /tmp/change-sf10.md
bench/results/pr_table.py --references bench/results/tpch/references-apple-m4-sf10.json \
    --main /tmp/main-sf10.md --change /tmp/change-sf10.md
```

`bench/results/pr_table.py` prints the Markdown table (columns: each reference engine, `main`, `change`,
Δ vs main, and the change as a multiple of the best reference) for pasting into the PR body. Re-record the
references file only when the dev machine, the engine versions or the data scale change.

## Results page

`bench/results/render.py` turns the saved records into one Markdown page per run, with the machine, OS, Plasma
commit, engine versions and settings, data and runs above every table, so a result is never published without
its provenance. It reads the `compare-*.json` records of `bench/compare/run.py` (all of them if no file is
given), and `--plasma` merges a saved run of Plasma itself, such as `bench/tpch/run.py --scale 1 | tee
bench/results/tpch/plasma-sf1.md`, into the same table, so Plasma's column sits next to the other engines':

```sh
bench/results/render.py --plasma bench/results/tpch/plasma-sf1.md \
    bench/results/tpch/compare-*.json -o bench/results/example/tpch-sf1.md --level 2   # or: just bench-results
```

The page is generated from the harness output, never edited by hand. Commit it under `bench/results/example/`
(the rest of `bench/results/` is git-ignored) and it shows up on the
[benchmarks page](https://frivol-io.github.io/plasma/benchmarks) of the docs, which includes it. The committed
example is TPC-H at SF1, Plasma vs DuckDB vs Polars. `tests/bench/test_render.py` covers the renderer on a
fixture record:

```sh
uv run --no-sync pytest tests/bench/test_render.py -q
```

## Kernel baseline

Median time per call on 4096 rows, from `blood bench pkg/core/kernels` (`-O3`) on an Apple M4,
macOS 15, Blood 0.0.25. "Before" is the row-by-row code these fast paths replaced (#35).

| Benchmark | Before (ns) | After (ns) | Speedup |
|---|---|---|---|
| `bench_add_i64` | 2212 | 1084 | 2.0x |
| `bench_add_f64` | 3554 | 1256 | 2.8x |
| `bench_compare_i64` | 14575 | 5344 | 2.7x |
| `bench_compare_scalar_f64` | 17036 | 5386 | 3.2x |
| `bench_filter_i64` | 17938 | 6594 | 2.7x |
| `bench_sum_i64` | 12099 | 1568 | 7.7x |

These loops are written without branches so the compiler vectorizes them, rather than with
`std.simd`, which has no 64-bit integer vectors yet (anomalyco/blood#740).

## Rules

Report median of several runs after a warm-up, publish hardware and versions with every
result, and never compare numbers from different machines. Results are published in the docs,
on the [benchmarks page](https://frivol-io.github.io/plasma/benchmarks), as a page that
`bench/results/render.py` generates from the saved records.
