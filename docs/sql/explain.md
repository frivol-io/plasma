# EXPLAIN

```text
EXPLAIN select_statement
EXPLAIN ANALYZE select_statement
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
plasma._sql.SqlError: syntax error: EXPLAIN shows the plans of a
    query and has no result to use here; leave it out
```

[Inspecting queries](../user-guide/inspecting-queries.md) explains the output: the logical plan,
the optimized plan and the physical plan.

`EXPLAIN ANALYZE` also runs the query and appends an `Execution` part that says what the run
produced: the result rows, the bytes spilled to disk, and — for a scan of a Parquet file — what
the scan read and what it skipped. For this query:

```{literalinclude} ../../tests/golden/explain_analyze_sql/filter.sql
:language: sql
```

the output is:

```{literalinclude} ../../tests/golden/explain_analyze_sql/filter.txt
:language: text
```

`pm.sql` refuses `EXPLAIN ANALYZE` like `EXPLAIN`, because it has no session to run the query in:

```{doctest}
>>> pm.sql("EXPLAIN ANALYZE SELECT 1")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: EXPLAIN ANALYZE runs the
    query to measure it and has no result to use here; leave it out
```

`LazyFrame.explain(analyze=True)` prints the same `Execution` part for a lazy frame (see
[Inspecting queries](../user-guide/inspecting-queries.md#explaining-a-lazy-frame-from-python)).

## Differences from PostgreSQL

The output is Plasma's own. These forms are errors:

| Form | Reason |
|---|---|
| `EXPLAIN VERBOSE` | Not needed: every column is always shown |
| `EXPLAIN (option, ...)`, such as `FORMAT JSON`, `COSTS` or `BUFFERS` | Not supported yet; write `ANALYZE` between `EXPLAIN` and the query, as in `EXPLAIN ANALYZE SELECT 1` |
| `EXPLAIN` before anything but a query | Plasma explains queries only; the DDL statements run on a session, see [statements](statements.md) |
