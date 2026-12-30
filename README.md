# Plasma

**A bloody fast dataframe and SQL engine written in [Blood](https://github.com/anomalyco/blood), with a Python-native API.**

> [!WARNING]
> Plasma is **pre-alpha**. Nothing works end to end yet and every API will change.
> Follow progress on the [roadmap board](https://github.com/orgs/frivol-io/projects) and the
> [milestones](https://github.com/frivol-io/plasma/milestones).

## Goals

- **One engine, two front ends.** A lazy, expression-based Python API and full analytical
  ANSI SQL compile to the same plan, optimizer and executor.
- **Fast on one core, scales to all of them.** A vectorized, push-based, morsel-driven executor
  runs the same pipeline code on 1 or N cores.
- **Larger than memory.** Streaming execution by default, with hash joins, aggregates, sorts and
  windows spilling to disk under a memory budget.
- **Open formats.** CSV, JSON/NDJSON, Parquet, Delta Lake and Apache Iceberg, read and write, on local
  disk, S3, GCS, Azure Blob/ADLS and HTTP(S).
- **Arrow inside.** Arrow-compatible memory layout with zero-copy exchange with pyarrow, pandas,
  and other Arrow-based tools.
- **Show the work.** `EXPLAIN ANALYZE` reports rows, time, memory and spill for every operator.
- **Measured, not claimed.** Benchmarked continuously against other leading engines on
  TPC-H, ClickBench and the H2O db-benchmark.

## What it will look like

This is the target API. It does not run yet.

```python
import plasma as pm

orders = pm.scan_parquet("s3://bucket/orders/*.parquet")
top = (
    orders.filter(pm.col("status") == "shipped")
    .group_by("customer_id")
    .agg(pm.col("amount").sum().alias("revenue"))
    .sort("revenue", descending=True)
    .limit(10)
)
print(top.explain(analyze=True))
df = top.collect()

# Table names resolve to DataFrames in scope, so `orders` needs no registration.
pm.sql("SELECT customer_id, sum(amount) FROM orders GROUP BY customer_id")
```

## Object storage and TLS

S3, GCS, Azure and HTTPS access goes over TLS that is **unaudited and not for production**:
by default Blood's own TLS implementation, or AWS-LC through FFI when a backend config sets
`tls: .AwsLc` (the `awslc` library uses a vetted crypto library but is not audited end to end
either) ([design notes](docs/internals/design.md#remote-storage-and-tls)). Until this changes,
Plasma will print a warning when it opens its first remote connection.

## Building from source

See [`AGENTS.md`](AGENTS.md#commands) for the toolchain install and all build, test and docs
commands. Short version:

```sh
just setup    # pinned Blood toolchain, uv environment, prek git hooks
just ci       # every check and test CI runs, through prek
```

## Contributing

Contributions are welcome. Read [`CONTRIBUTING.md`](CONTRIBUTING.md) first: Plasma uses
Conventional Commits, DCO sign-off, rebase-only merges, and requires tests and docs with every change.

## Related repositories

- [`frivol-io/dbt-plasma`](https://github.com/frivol-io/dbt-plasma): dbt adapter (SQL and Python models).

## License

Apache License 2.0. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
