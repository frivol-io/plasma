# Inspecting queries

A plan shows what Plasma does to answer a query: which tables and columns it reads, how it joins them, and
where it filters rows. In Python, [`LazyFrame.explain()`](#explaining-a-lazy-frame-from-python) prints it. For
`pm.sql` this is not possible yet.

## Reading a plan

For this query:

```{literalinclude} ../../tests/golden/explain/guide.sql
:language: sql
```

the plan is:

```{literalinclude} ../../tests/golden/explain/guide.txt
:language: text
```

It has three parts:

- **Logical plan**: the query as written. Read it from the bottom up: each line takes the rows of
  the lines indented below it.
- **Optimized plan**: the same query after Plasma [optimized it](optimizing.md). Here `10 + 5` became `15`, the
  filter moved below the join, and each scan lists only the columns the query uses.
- **Physical plan**: how it runs, as a [tree of pipelines](#the-physical-plan-tree). Each pipeline is a
  subtree whose top line is what it returns and whose bottom line is where its rows come from, so the
  rows flow from the bottom up. A line marked `[breaker]` has to see all its rows before a later pipeline
  can use them, so this is where memory goes. `after 1` means that pipeline 1 must finish first.

## The physical plan tree

Each pipeline is one subtree, counted from 1 in the order they run:

```{literalinclude} ../../tests/golden/explain_tree/breaker_join.txt
:language: text
:lines: 13-
```

Read a subtree from the bottom up: the scan reads its table, the join looks each row up in the hash
table that pipeline 1 built, the project picks the columns, and `Result` returns them. The sink of a
pipeline is its top line; when it is a breaker, it carries the `[breaker]` mark, as the hash table
above does.

The line of a pipeline also says how many rows its source is expected to read and into how many morsels
the scheduler cuts them — a morsel is the batch of rows one worker takes at a time, at most 100,000
rows:

```{literalinclude} ../../tests/golden/explain_tree/morsels.txt
:language: text
:lines: 12-14
```

6,001,215 rows are 61 morsels. `[rows unknown]` means that nothing is known about the source, as for
the groups a pipeline hands to the next one. Without any statistics, the plans have no row notes at
all.

## How many rows Plasma expects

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
The pipeline lines of the [physical plan tree](#the-physical-plan-tree) carry the same notes for the rows a
pipeline reads.

## Details to look for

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

## Explaining a lazy frame from Python

`explain()` returns the plan as text. It does not run the query, so you can still call `collect()` after it:

```{doctest}
>>> import plasma as pm
>>> orders = pm.DataFrame({
...     "city": ["Oslo", "Lima", "Oslo"],
...     "qty": [2, 5, 3],
... })
>>> lf = orders.lazy().filter(pm.col("qty") > 2)
>>> print(lf.explain())
Logical plan
  Filter t.qty > CAST(2 AS bigint)
    Scan frame_src (city, qty)
<BLANKLINE>
Optimized plan
  Filter t.qty > CAST(2 AS bigint) [2 rows]
    Scan frame_src (city, qty), may skip unless t.qty > CAST(2 AS
        bigint) [3 rows]
<BLANKLINE>
Physical plan
  Pipeline 1 [3 rows, 1 morsel]
    Result
      Filter t.qty > CAST(2 AS bigint)
        Scan frame_src (city, qty), may skip unless t.qty > CAST(2 AS
            bigint)
<BLANKLINE>
```

`explain(format="json")` returns the same parts as JSON:

```{doctest}
>>> import json
>>> doc = json.loads(lf.explain(format="json"))
>>> doc["version"], [p["title"] for p in doc["parts"]]
(2, ['Logical plan', 'Optimized plan', 'Physical plan'])
```

[EXPLAIN as JSON](../sql/explain-json.md) describes every field.

`explain(analyze=True)` also runs the query. The output then has two more parts. `Execution` gives the number of
rows, the bytes written to temporary files and, for a Parquet file, how much was read and skipped. `Operators`
shows what each step did:

```{doctest}
>>> print(lf.explain(analyze=True).split("Execution")[1])
<BLANKLINE>
  Result rows: 2
  Spilled bytes: 0
<BLANKLINE>
Operators
  Pipeline 1 [time ... ms, memory ... bytes]
    Result [rows in 2, time ... ms, finish ... ms]
      Filter t.qty > CAST(2 AS bigint) [rows 2, time ... ms]
        Scan frame_src (city, qty), may skip unless t.qty > CAST(2
            AS bigint) [rows 3, time ... ms]
<BLANKLINE>
```

The `Operators` part shows the physical plan again, now with what each step did:

| Value | Meaning |
|---|---|
| `time` of a pipeline | From its start to its end |
| `memory` | The most memory the query had reserved while this pipeline ran |
| `spilled` | Bytes it wrote to temporary files. Left out if there are none |
| `rounds` | How often it ran, in a recursive query |
| `rows` | Rows the step returned. The top line says how many rows came in |
| `time` of a step | Time spent in the step, added up over all workers, so it can be more than the time of the pipeline |
| `finish` | Time after the last row came in, such as merging sorted rows |

To find the slow part of a query, look for the pipeline with the most time, and then for the step in it with the
most time.

## A progress bar for long queries

Put the query in a `pm.progress()` block:

```{doctest}
>>> with pm.progress():
...     rows = lf.collect().to_pylist()
```

A query that takes longer than half a second then shows a line like this on standard error, also in a notebook:

```text
[###################...........]  65% of the rows read, step 1 of 3, 0.5 s
```

- **Rows read** is how much of the tables has been read. Work that comes after reading, such as sorting, is not part
  of it, so the bar can stay at 100% for a while.
- **Step** is the [pipeline](#the-physical-plan-tree) that runs.

`collect()`, `to_arrow()`, `to_pandas()`, `sink_csv()`, `sink_parquet()` and `pm.sql` show a bar. `pm.sql` can return
before all rows are read. `to_arrow()` on its result then shows a bar for the rest. Opening files, and reading a Delta
table, happens before the bar starts.

To send the bar somewhere else, use `pm.progress(file=...)`.

## Plans in a notebook

`plan()` returns the plan as an object. Put it on the last line of a notebook cell to see it:

```{doctest}
>>> plan = lf.plan(analyze=True)
>>> plan
Plan: 2 rows in ... ms
```

The notebook shows a table with each step, the rows it returned and its worker time: the time spent in it, added up
over all workers. The bar is its share of the worker time of the whole query. Below the table you can open the
logical, optimized and physical plan. Without `analyze=True` the query does not run, and you see only the plans.

`plan.data` is the dictionary that [`explain(format="json")`](../sql/explain-json.md) describes:

```{doctest}
>>> plan.data["execution"]["rows"]
2
```

## Open a run in Perfetto

[Perfetto](https://ui.perfetto.dev) shows a run on a timeline. Save the run to a file:

```{doctest}
>>> import os, tempfile
>>> path = os.path.join(tempfile.mkdtemp(), "trace.json")
>>> lf.plan(analyze=True).write_trace(path)
```

Open <https://ui.perfetto.dev>, choose **Open trace file** and pick the file. You see:

- **Pipelines**: when each pipeline ran. Click one for its memory and the bytes it spilled.
- **Steps, by share of worker time**: how the time of a pipeline was divided over its steps. Steps run at the same
  time and Plasma adds up their time over all workers, so the order and the exact start of a step are not measured.
  Click one for its rows and its time.
- **Reserved memory**: the most memory the query had reserved during each pipeline.

Plasma does not send the file anywhere.

## EXPLAIN ANALYZE in SQL

In a session that runs statements, `EXPLAIN query` prints the plan and `EXPLAIN ANALYZE query` also runs the
query. For example, this statement:

```{literalinclude} ../../tests/golden/explain_analyze_sql/aggregate.sql
:language: sql
```

ends with:

```{literalinclude} ../../tests/golden/explain_analyze_sql/aggregate.txt
:language: text
:lines: 21-
```

In this example every time is shown as 1.00 ms.

See [EXPLAIN](../sql/explain.md) for the syntax and the forms that are errors.
