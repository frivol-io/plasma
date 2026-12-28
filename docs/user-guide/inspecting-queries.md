# Inspecting queries

:::{note}
Status: the engine produces the plans on this page, but Plasma cannot run SQL from Python yet, and there is no
DataFrame API, so neither [`EXPLAIN`](../sql/explain.md) nor `df.explain()` can be called so far.
:::

A plan shows what Plasma does to answer a query. Look at it to see which tables and columns are read, how
tables are joined, and where rows are filtered. For this query:

```{literalinclude} ../../tests/golden/explain/guide.sql
:language: sql
```

the text is:

```{literalinclude} ../../tests/golden/explain/guide.txt
:language: text
```

It has three parts:

- **Logical plan**: the query as written. Read it from the bottom up: each line takes the rows of
  the lines indented below it.
- **Optimized plan**: the same query after Plasma [optimized it](optimizing.md). Here `10 + 5` became `15`, the
  filter moved below the join, and each scan lists only the columns the query uses.
- **Physical plan**: how it runs. A pipeline passes rows from its first line to its last without
  waiting for the rest. A line marked `[breaker]` has to see all its rows before a later pipeline can use
  them, so this is where memory goes. `after 1` means that pipeline 1 must finish first.

If something is known about the tables, each line of the optimized plan ends with how many rows Plasma expects:

```{literalinclude} ../../tests/golden/explain_rows/filter_group.txt
:language: text
:lines: 8-12
```

- `[1000 rows]` was counted.
- `[about 375 rows]` is an estimate. It assumes that values are spread evenly and that columns have nothing to do
  with each other, so the real number can be very different.
- `[at most 1000 rows]` means that Plasma cannot tell how many rows a condition keeps, for example with `LIKE`.
- `[rows unknown]` means that nothing is known about a table.

Estimates decide the [order of joins](optimizing.md#joins-run-in-a-good-order), but not which rows the query returns.

Expressions are written as SQL. A name after `AS` is the name of the column in the lines above.

`Scan sales (...), may skip unless s.price > 15` means that the scan knows the filter and may leave out data in
which no row meets it. The filter still runs on the rows that were read. [Parquet files](optimizing.md#data-in-parquet-files-is-skipped)
can do this; tables in memory and CSV files are read completely.

If a plan cannot be made, its part has the reason instead.

A `Nested loop` compares every row of one side with every row of the other. That is slow for large tables. Joins
without an equality between their two sides, in `ON` or in `WHERE`, need one. If nothing is known about a table, tables
are joined in the order you write them. `FROM a, b, c WHERE a.id = c.id AND b.id = c.id` then has one too, because
nothing links `a` and `b`. Write `FROM a, c, b` instead.

Long plans are shortened: anything nested more than 100 levels deep prints as `...`, and a line stops
after 4,000 bytes. Line breaks and other control characters in names and values print as escapes, for
example `E'a\u000ab'`.
