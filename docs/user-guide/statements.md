# Statements

```{testsetup}
import os, shutil, tempfile
folder, start = tempfile.mkdtemp(), os.getcwd()
os.chdir(folder)
```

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

Other statements do not work in `pm.sql`. To run them, open a [connection](connections.md):

```{doctest}
>>> with pm.connect("data") as con:
...     done = con.sql("CREATE TABLE t AS SELECT 1 AS x")
...     con.sql("SELECT x FROM t").to_arrow().to_pydict()
{'x': [1]}
```

To run a file with several statements, use `pm.run_script("setup.sql", dir="data")`. It returns what the last statement
did as a `pyarrow.Table`. The `plasma` command does the same and prints it:

```sh
plasma sql setup.sql --dir data --table events=events.parquet
```

Without a connection, do this instead:

| Instead of | Do this |
|---|---|
| `CREATE VIEW` | Keep the query in a variable, or name it with [`WITH`](../sql/common-table-expressions.md) |
| `CREATE TABLE AS`, `COPY ... TO` | [Write a file](writing-data.md) |
| `COPY ... FROM` | [Read a file](reading-data.md) |
| `EXPLAIN` | [`LazyFrame.explain()`](inspecting-queries.md#explaining-a-lazy-frame-from-python) |
| `INSERT` | Use a [connection](connections.md) |
| `UPDATE`, `DELETE` | Not possible yet |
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

```{testcleanup}
os.chdir(start)
shutil.rmtree(folder)
```
