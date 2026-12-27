---
name: plasma
description: Use Plasma, the Blood-based dataframe and SQL engine, from Python (`import plasma as pm`). Use when a task reads, queries or writes CSV, Parquet, JSON, Delta or Iceberg data with Plasma, or tunes a Plasma query with explain().
---

# Plasma

Plasma is **pre-alpha**. Only `plasma.__version__` works today. Do not write code against the
planned API below until this skill says it is implemented; check `plasma.__version__` and the
docs at https://frivol-io.github.io/plasma/ first.

## Status

| Feature | Status |
|---|---|
| `import plasma`, `plasma.__version__` | available |
| Lazy expression API (`pm.scan_parquet`, `pm.col`, `collect`) | planned (M1) |
| `pm.sql(...)` | planned (M1) |
| `explain(analyze=True)` | planned (M1) |
| Object storage (S3, GCS, Azure) | planned (M5), not for production |

Examples in this skill are executed in CI, so anything shown as available really works.
