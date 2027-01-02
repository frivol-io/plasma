# EXPLAIN

```text
EXPLAIN select_statement
EXPLAIN ANALYZE select_statement
EXPLAIN (option, ...) select_statement
```

| Option | Meaning |
|---|---|
| `ANALYZE` | Also run the query, like `EXPLAIN ANALYZE`. `ANALYZE FALSE` turns it off |
| `FORMAT TEXT` | Plans as text, the default |
| `FORMAT JSON` | Plans as [JSON](explain-json.md), for tools |

`EXPLAIN` shows how Plasma would run a [SELECT](select.md), without running it. The statement is
checked like any other, so an unknown column is an error. The physical plan prints as an indented
tree, one subtree per pipeline (see [Inspecting queries](../user-guide/inspecting-queries.md#the-physical-plan-tree)).
A plan has no rows, so from Python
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

`EXPLAIN ANALYZE` also runs the query and adds two parts. `Execution` says what the run produced: the
result rows, the bytes spilled to disk, and, for a scan of a Parquet file, what the scan read and
skipped. `Operators` says how many rows each step returned, how long it took and how much memory was
reserved. For this query:

```{literalinclude} ../../tests/golden/explain_analyze_sql/filter.sql
:language: sql
```

the output is as follows, with every time shown as 1.00 ms:

```{literalinclude} ../../tests/golden/explain_analyze_sql/filter.txt
:language: text
```

`pm.sql` refuses `EXPLAIN ANALYZE` like `EXPLAIN`, because the result of `pm.sql` is a table. Both work on a
[connection](../user-guide/connections.md):

```{doctest}
>>> pm.sql("EXPLAIN ANALYZE SELECT 1")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: EXPLAIN ANALYZE runs the
    query to measure it and has no result to use here; leave it out
```

`LazyFrame.explain(analyze=True)` prints the same parts for a lazy frame, and its page explains each value (see
[Inspecting queries](../user-guide/inspecting-queries.md#explaining-a-lazy-frame-from-python)).

## Differences from PostgreSQL

The output is Plasma's own. These forms are errors:

| Form | Reason |
|---|---|
| `EXPLAIN VERBOSE` | Not needed: every column is always shown |
| Other options, such as `COSTS` or `BUFFERS` | Not supported yet |
| `EXPLAIN` before anything but a query | Plasma explains queries only; the DDL statements run on a session, see [statements](statements.md) |
