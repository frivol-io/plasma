# User guide

:::{note}
Status: design only. Pages are added as features land (milestone M1 onward).
:::

```{toctree}
:maxdepth: 1

sql-from-python
data-types
optimizing
threads
memory
errors
inspecting-queries
```

Planned chapters:

- Lazy queries: `scan_*`, expressions, `collect()`
- Expressions: `pm.col`, arithmetic, strings, dates, window expressions
- Joins, aggregations and sorting
- Measuring queries with `explain(analyze=True)`
- Interoperability with Arrow and pandas
