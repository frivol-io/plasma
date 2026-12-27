# EXPLAIN

:::{note}
Status: Plasma parses `EXPLAIN`, but cannot run SQL statements yet, so the plans cannot be read
from Python so far.
:::

```text
EXPLAIN select_statement
```

`EXPLAIN` shows how Plasma would run a [SELECT](select.md), without running it. The statement is checked
like any other, so an unknown column is an error.
[Inspecting queries](../user-guide/inspecting-queries.md) explains the output.

## Differences from PostgreSQL

The output is Plasma's own. These forms are errors:

| Form | Reason |
|---|---|
| `EXPLAIN ANALYZE` | Not supported yet: it has to run the query |
| `EXPLAIN VERBOSE` | Not needed: every column is always shown |
| `EXPLAIN (option, ...)`, such as `FORMAT JSON`, `ANALYZE`, `COSTS` or `BUFFERS` | Not supported yet |
| `EXPLAIN` before anything but `SELECT` | Plasma has no other statements yet |
