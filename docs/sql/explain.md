# EXPLAIN

```text
EXPLAIN select_statement
```

`EXPLAIN` shows how Plasma would run a [SELECT](select.md), without running it. The statement is
checked like any other, so an unknown column is an error. A plan has no rows, so from Python
`pm.sql` refuses it; call `LazyFrame.explain()` on a lazy frame instead — it prints the same plans
(see [Inspecting queries](../user-guide/inspecting-queries.md#explaining-a-lazy-frame-from-python)):

```{doctest}
>>> import plasma as pm
>>> pm.sql("EXPLAIN SELECT 1")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: EXPLAIN shows the plans of a query and has no result to use here; leave it out
```

[Inspecting queries](../user-guide/inspecting-queries.md) explains the output: the logical plan,
the optimized plan and the physical plan.

## Differences from PostgreSQL

The output is Plasma's own. These forms are errors:

| Form | Reason |
|---|---|
| `EXPLAIN ANALYZE` | Not supported yet: it has to run the query |
| `EXPLAIN VERBOSE` | Not needed: every column is always shown |
| `EXPLAIN (option, ...)`, such as `FORMAT JSON`, `ANALYZE`, `COSTS` or `BUFFERS` | Not supported yet |
| `EXPLAIN` before anything but a query | Plasma explains queries only; the DDL statements run on a session, see [statements](statements.md) |
