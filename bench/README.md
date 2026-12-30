# Benchmarks

Plasma is measured against other leading engines on the same machine, with the same data and settings.

| Suite | Scale | Status |
|---|---|---|
| Micro-benchmarks (`bench_*` in `pkg/**`) | n/a | `blood bench` |
| [TPC-H](#tpc-h) | SF1, SF10, SF100 | all 22 queries give the right answer at SF1, also under a 64 MiB limit |
| [Scaling](#scaling) | 8M rows, made in memory | runs; one worker against all cores |
| [ClickBench](#clickbench) | 1M rows by default, up to 100M | 42 of 43 queries run |
| H2O db-benchmark (groupby, join) | 0.5 GB to 50 GB | planned (M2) |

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
in front of each query that reads the files and gives the columns the names and types of the original table:

- The column names are in lower case, since unquoted names such as `UserID` fold to lower case.
- Texts are stored as bytes without a UTF-8 annotation, so they are read as `bytea` and converted with
  `convert_from(column, 'UTF8')`.
- `EventDate` is stored as days since 1970 and becomes `DATE '1970-01-01' + EventDate`; `EventTime` is stored as
  seconds and becomes `TIMESTAMP '1970-01-01 00:00:00' + make_interval(0, 0, 0, 0, 0, 0, EventTime)`.

A Plasma table is one file, so with `--files` above 1 the files are joined with `UNION ALL`, which collects what
each file gives before the query goes on. The times of several files include that step; those of one file and of
`--single` do not.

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
result, and never compare numbers from different machines. Results are published in the docs.
