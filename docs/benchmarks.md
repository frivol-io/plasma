# Benchmarks

:::{note}
The numbers below are one example run, not a published comparison.
:::

Plasma is measured on standard workloads against other leading engines:
[TPC-H](https://www.tpc.org/tpch/), [ClickBench](https://github.com/ClickHouse/ClickBench) and the
[H2O db-benchmark](https://h2oai.github.io/db-benchmark/), plus micro-benchmarks and scaling runs.
The harness, its options and the numbers of past runs are in
[`bench/README.md`](https://github.com/frivol-io/plasma/blob/main/bench/README.md).

**The rules.** Report the median of several runs after a warm-up, publish the hardware and the
versions with every result, and never compare numbers from different machines. A result is only
valid with the machine, OS, Plasma commit, engine versions, data scale and settings recorded next
to it, so every runner prints them above its tables and saves them with the numbers.

## How a results page is made

1. Run a suite. `bench/tpch/run.py` runs Plasma's own queries and prints the table with that header;
   save the whole output, header included:

   ```sh
   bench/tpch/run.py --scale 1 | tee bench/results/tpch/plasma-sf1.md
   ```

   `bench/compare/run.py` runs the same query texts, data files and run protocol on the other engines
   (DuckDB and Polars, pinned in the script) and saves a JSON record with the same provenance next to
   its Markdown table:

   ```sh
   uv run --script bench/compare/run.py --suite tpch --scale 1   # writes bench/results/tpch/compare-*.json
   ```

2. Render the records into one page with `bench/results/render.py`:

   ```sh
   bench/results/render.py --plasma bench/results/tpch/plasma-sf1.md \
       bench/results/tpch/compare-*.json -o bench/results/example/tpch-sf1.md --level 2
   ```

   With no record given, every `bench/results/*/compare-*.json` is rendered, oldest first.
   `--plasma` merges a saved Plasma run into the same table, so Plasma's column sits next to the other
   engines'. The page is written to stdout, or to `--output`.

3. Commit the page under `bench/results/example/` — the rest of `bench/results/` is git-ignored — and
   include it below, so the docs show it. Every section of the page records the date, machine, OS,
   Plasma commit, engine versions and settings, data and runs above its table, which tells the
   results of one release apart from another's.

## Out-of-core and real-world suites

Two suites measure what the TPC-H, ClickBench and H2O pages above do not: data that does not fit in
memory, and realistic data sets in the formats they really come in. Both are in
[`bench/README.md`](https://github.com/frivol-io/plasma/blob/main/bench/README.md) with their options.

The out-of-core suite (`bench/outofcore`, `just bench-outofcore`) generates a fact table and a
dimension, larger than the memory budget given with `--memory-limit`, and runs eight sort, join and
group-by workloads over them. Every run records the wall time, the bytes written to spill files (the
same counter `EXPLAIN ANALYZE` reports) and the peak memory of the process, checks the answer
against one computed by DuckDB, and saves a JSON record with all of it and its provenance under
`bench/results/outofcore`. The scale is configurable from a 1M-row default that a smoke run uses
in seconds up to multi-GB with `--rows 100000000` under a 64 MiB limit.

The streaming suite (`bench/streaming`) runs the TPC-H queries under a memory limit too small to
hold the data, on Plasma (`--memory-limit`, spilling), DuckDB (`SET memory_limit`, spilling to
disk) and Polars (`collect(engine="streaming")`, morsel-based) at the same time, and records the
peak memory of each engine's process next to its times. It answers "who actually stays under the
limit and how fast is each engine when the data does not fit in memory" on the same machine, data
and queries. See [`bench/README.md`](https://github.com/frivol-io/plasma/blob/main/bench/README.md)
for its options; its JSON record goes to `bench/results/streaming`.

The real-world suite (`bench/realworld`, `just bench-realworld`) runs a bundle — a `tables.txt` of
tables (Parquet or CSV files and globs, and Delta Lake or Iceberg table folders read through their
logs), `queries/NN.sql` and optional `answers/NN.txt` — so any local copy of a public data set can
be measured the same way: TPC-DS after `dsdgen` and a conversion to Parquet, ClickBench's `hits`
files, or the TPC-H data the first suite uses. It ships with a small TPC-DS-style example bundle
that a smoke run checks end to end, and records its JSON under `bench/results/realworld`. Delta and
Iceberg tables on object storage are read through the `objstore` layers described in
[the storage docs](formats/storage.md); until a `Transport` for S3 and Azure exists, export such a
table to Parquet and point the bundle at that.

## Published results

The example below is TPC-H at scale factor 1 — Plasma against DuckDB and Polars — measured locally on
the machine named in its header, at the Plasma commit it names, with the commands above.

```{include} ../bench/results/example/tpch-sf1.md
:relative-docs: docs/
:relative-images:
```
