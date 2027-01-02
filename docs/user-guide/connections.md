# Connections

```{testsetup}
import os, shutil, tempfile
folder, start = tempfile.mkdtemp(), os.getcwd()
os.chdir(folder)
```

`pm.sql` runs one query and keeps nothing. To keep tables between statements, open a data directory with
`pm.connect`:

```{doctest}
>>> import plasma as pm
>>> con = pm.connect("data")
>>> made = con.sql("CREATE TABLE fruit AS SELECT 'fig' AS name")
>>> more = con.sql("INSERT INTO fruit VALUES ('plum')")
>>> con.sql("SELECT name FROM fruit").to_arrow().to_pydict()
{'name': ['fig', 'plum']}
>>> con.close()
```

The directory is made if it does not exist. Each table is a Parquet file in it, here `data/fruit.parquet`, and each
`.parquet` file that is there already is a table. So the table is still there the next time:

```{doctest}
>>> with pm.connect("data") as con:
...     con.sql("SELECT count(*) AS n FROM fruit").to_arrow().to_pydict()
{'n': [2]}
```

`with` closes the connection at the end of the block.

## The data directory

Everything you make is a file in the directory, so you can also copy, back up or read it with other tools:

| File | What it is |
|---|---|
| `fruit.parquet` | the table `fruit` |
| `cheap.view.sql` | the [view](../sql/views.md) `cheap`, as the statement that made it |
| `sales/` with a file `.plasma-schema` | the [schema](../sql/create-schema.md) `sales` |
| `sales/fruit.parquet` | the table `sales.fruit` |

Plasma ignores all other files and folders.

## What you can run

`con.sql` runs one [statement](../sql/statements.md): a query, `INSERT`, `COPY`, `EXPLAIN`, or one that
creates, renames or drops a table, view or schema. To run a file with several statements, use
[`pm.run_script`](statements.md#what-to-use-instead).

A query returns the same [`Result`](sql-from-python.md) as `pm.sql`. Any other statement returns one row that says
what it did and how many rows it wrote. `rows` is empty for statements that write no rows:

```{doctest}
>>> con = pm.connect("data")
>>> con.sql("INSERT INTO fruit VALUES ('pear')").to_arrow().to_pydict()
{'result': ['inserted 1 rows into fruit'], 'rows': [1]}
>>> con.sql("DROP TABLE fruit").to_arrow().to_pydict()
{'result': ['dropped tables fruit'], 'rows': [None]}
```

## Use your own data

Pass a table as a keyword argument. It exists for that statement only:

```{doctest}
>>> import pyarrow as pa
>>> stock = pa.table({"name": ["fig", "plum"], "qty": [3, 0]})
>>> made = con.sql(
...     "CREATE TABLE in_stock AS SELECT * FROM s WHERE qty > 0",
...     s=stock,
... )
>>> con.sql("SELECT name, qty FROM in_stock").to_arrow().to_pylist()
[{'name': 'fig', 'qty': 3}]
>>> con.close()
```

It can be anything that [`pm.sql` takes](sql-from-python.md), except a Delta table. For a Delta table, pass the result of
a `pm.sql` query that reads it.

- Unlike `pm.sql`, `con.sql` does not look for tables in your variables. Otherwise a variable could take the place of a
  table with the same name.
- The name cannot be that of a table or view in the connection.
- A view cannot read such a table, because the view stays and the table does not.

## Several connections and threads

- Several threads can use one connection. Their statements run one after the other. Each statement uses all cores.
- A connection sees the tables and views that were there when you opened it, and the ones it made itself. It does not see tables
  that another connection adds later.
- Do not change one directory from two connections or two processes at the same time. Plasma has no transactions.

## Results and changing tables

Plasma makes the rows of a large result while you read them. If you run a statement that is not a query before you have
read a result of the same connection, Plasma first makes the rest of its rows and keeps them in memory. So the result
stays as it was. To save that memory, read a large result before you change its tables.

```{testcleanup}
os.chdir(start)
shutil.rmtree(folder)
```
