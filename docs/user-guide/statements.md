# Statements

From Python, Plasma runs one statement at a time: one call to
[`pm.sql`](sql-from-python.md). Semicolons before and after the statement are ignored. A second
statement in one call is an error:

```{doctest}
>>> import plasma as pm
>>> pm.sql("SELECT 1; SELECT 2")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: found a second statement; run one statement at a time
```

## What `pm.sql` runs

Only statements that return rows: a [query](../sql/select.md) — `SELECT`, a
[`WITH`](../sql/common-table-expressions.md) in front of it, `VALUES`, `TABLE name`, set operations —
and nothing else. The rows come back as a `Result`.

```{doctest}
>>> pm.sql("VALUES (1, 'a'), (2, 'b')").to_arrow().to_pydict()
{'column1': [1, 2], 'column2': ['a', 'b']}
```

## Statements that need a session

`CREATE VIEW`, `DROP VIEW`, `CREATE TABLE AS`, `INSERT INTO` and `COPY` are parsed and planned, but
they return no rows and change a session's catalog, data directory or files. An engine session runs
one statement at a time and keeps those between statements; `pm.sql` has no session, so it refuses
them and says so:

```{doctest}
>>> for stmt in [
...     "CREATE VIEW v AS SELECT 1 AS x",
...     "DROP VIEW v",
...     "CREATE TABLE t AS SELECT 1 AS x",
...     "INSERT INTO t VALUES (1)",
...     "COPY t TO 'out.csv'",
... ]:
...     try:
...         pm.sql(stmt)
...     except pm.SqlError as e:
...         print(f"{stmt!r} -> {e}")
'CREATE VIEW v AS SELECT 1 AS x' -> syntax error: CREATE VIEW stores a query under a name and returns no rows; run it as a statement on a session, not as a query
'DROP VIEW v' -> syntax error: DROP VIEW removes a stored query and returns no rows; run it as a statement on a session, not as a query
'CREATE TABLE t AS SELECT 1 AS x' -> syntax error: CREATE TABLE AS writes a file and returns no rows; run it as a statement on a session, not as a query
'INSERT INTO t VALUES (1)' -> syntax error: INSERT INTO adds rows to a table and returns no rows; run it as a statement on a session, not as a query
"COPY t TO 'out.csv'" -> syntax error: COPY moves rows between a table and a file and returns no rows; run it as a statement on a session, not as a query
```

The syntax of each lives on its SQL reference page: [views](../sql/views.md),
[`CREATE TABLE AS`](../sql/create-table-as.md), [`INSERT INTO`](../sql/insert.md) and
[`COPY`](../sql/copy.md).

`EXPLAIN` is refused for the same reason — a plan has no rows; explain a lazy frame from Python
instead, with [`LazyFrame.explain()`](inspecting-queries.md):

```{doctest}
>>> pm.sql("EXPLAIN SELECT 1")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: EXPLAIN shows the plans of a query and has no result to use here; leave it out
```

Everything else that changes state is a syntax error that names what is supported — `UPDATE`,
`DELETE`, `CREATE TABLE` with a column list, transactions, and `$1`-style parameters:

```{doctest}
>>> pm.sql("DELETE FROM t")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: expected SELECT, but found `DELETE`; only queries, EXPLAIN, CREATE VIEW, DROP VIEW, CREATE TABLE AS, INSERT and COPY are supported so far
>>> pm.sql("CREATE TABLE t (a INTEGER)")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: CREATE TABLE with a column list is not supported; write CREATE TABLE name AS query, which takes the columns from the query
>>> pm.sql("SELECT $1")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: parameter $1 has no value, because parameters are not supported yet; write the value in the query
```

## The Python way around them

- **Tables** come from the host language: variables and keyword arguments of `pm.sql`, including
  file paths — see [SQL from Python](sql-from-python.md) and [Reading data](reading-data.md).
- **Files** are written with the sinks — see [Writing data](writing-data.md).
- **Stored queries** (views) have no Python API yet; run the query each time, or inline it with a
  `WITH` name in the SQL text.
