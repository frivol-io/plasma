# User guide

:::{note}
Status: design only. Pages are added as features land (milestone M1 onward).
:::

```{toctree}
:maxdepth: 1

data-types
optimizing
threads
errors
inspecting-queries
```

Planned chapters:

- Lazy queries: `scan_*`, expressions, `collect()`
- Expressions: `pm.col`, arithmetic, strings, dates, window expressions
- Joins, aggregations and sorting
- SQL from Python: `pm.sql(...)` and registering DataFrames as tables
- Larger-than-memory data: streaming and `memory_limit`
- Measuring queries with `explain(analyze=True)`
- Interoperability with Arrow and pandas
