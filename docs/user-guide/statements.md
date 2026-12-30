# Statements

`pm.sql` runs one [query](../sql/select.md) per call: a statement that returns rows, such as `SELECT`,
`WITH ... SELECT` or `VALUES`.

```{doctest}
>>> import plasma as pm
>>> pm.sql("VALUES (1, 'a'), (2, 'b')").to_arrow().to_pydict()
{'column1': [1, 2], 'column2': ['a', 'b']}
```

A second statement in the same call is an error:

```{doctest}
>>> pm.sql("SELECT 1; SELECT 2")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: found a second statement; run
    one statement at a time
```

## What to use instead

Other statements do not work in `pm.sql`. From Python, do this:

| Instead of | Do this |
|---|---|
| `CREATE VIEW` | Keep the query in a variable, or name it with [`WITH`](../sql/common-table-expressions.md) |
| `CREATE TABLE AS`, `COPY ... TO` | [Write a file](writing-data.md) |
| `COPY ... FROM` | [Read a file](reading-data.md) |
| `EXPLAIN` | [`LazyFrame.explain()`](inspecting-queries.md#explaining-a-lazy-frame-from-python) |
| `INSERT`, `UPDATE`, `DELETE` | Not possible from Python yet |
| parameters such as `$1` | Write the value in the query |

The error says so too:

```{doctest}
>>> pm.sql("EXPLAIN SELECT 1")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: EXPLAIN shows the plans of a
    query and has no result to use here; leave it out
>>> pm.sql("SELECT $1")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: parameter $1 has no value, because
    parameters are not supported yet; write the value in the query
```

:::{note}
The engine itself can run `CREATE VIEW`, `DROP VIEW`, `CREATE TABLE AS`, `INSERT INTO` and `COPY`, but only
in a session, which keeps tables between statements. Python has no sessions yet. The
[SQL reference](../sql/statements.md) describes these statements.
:::
