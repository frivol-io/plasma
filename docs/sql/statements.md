# Statements

Plasma runs one statement at a time. From Python, that is one call to
[`pm.sql`](../user-guide/sql-from-python.md):

```{doctest}
>>> import plasma as pm
>>> pm.sql("SELECT 1 AS one, 'a' AS letter").to_arrow().to_pydict()
{'one': [1], 'letter': ['a']}
```

Semicolons before and after the statement are ignored. A second statement, or an empty text, is
an error:

```{doctest}
>>> pm.sql("SELECT 1; SELECT 2")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: found a second statement;
    run one statement at a time
```

## Queries

The only statements that return rows are queries:

- [`SELECT ...`](select.md), with its `FROM`, `WHERE`, `GROUP BY`, `ORDER BY`, `LIMIT` and other
  clauses;
- a [common table expression](common-table-expressions.md) in front of any of these:
  `WITH ... SELECT ...`;
- `VALUES (row), ...`;
- `TABLE name`, which is `SELECT * FROM name`;
- any of these in parentheses, combined with
  [set operations](set-operations.md) (`UNION`, `INTERSECT`, `EXCEPT`).

```{doctest}
>>> pm.sql("VALUES (1, 'a'), (2, 'b')").to_arrow().to_pydict()
{'column1': [1, 2], 'column2': ['a', 'b']}
```

## EXPLAIN

`EXPLAIN query` shows the plans of a query instead of running it, and `EXPLAIN ANALYZE query`
also runs the query and reports what the run produced; see [EXPLAIN](explain.md). A plan has no
rows, so `pm.sql` refuses both:

```{doctest}
>>> pm.sql("EXPLAIN SELECT 1")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: EXPLAIN shows the plans of a
    query and has no result to use here; leave it out
```

## DDL and DML

These statements return no rows. They need a [connection](../user-guide/connections.md), and `pm.sql` refuses them:

- [`CREATE VIEW` and `DROP VIEW`](views.md)
- [`CREATE TABLE AS`](create-table-as.md)
- [`DROP TABLE`](drop-table.md)
- [`INSERT INTO`](insert.md)
- [`COPY`](copy.md)

Everything else is not supported: `UPDATE`, `DELETE`, `CREATE TABLE` with a column list, `ALTER`, `GRANT` and
transactions. The error says so:

```{doctest}
>>> pm.sql("CREATE TABLE t (a INTEGER)")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: CREATE TABLE with a column
    list is not supported; write CREATE TABLE name AS query, which
    takes the columns from the query
>>> pm.sql("CREATE TABLE t AS SELECT 1 AS x")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: CREATE TABLE AS writes a
    file and returns no rows; run it as a statement on a session,
    not as a query
>>> pm.sql("INSERT INTO t VALUES (1)")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: INSERT INTO adds rows to a
    table and returns no rows; run it as a statement on a session,
    not as a query
>>> pm.sql("COPY t TO 'out.csv'")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: COPY moves rows between a
    table and a file and returns no rows; run it as a statement on a
    session, not as a query
>>> pm.sql("DELETE FROM t")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: expected SELECT, but found
    `DELETE`; only queries, EXPLAIN, CREATE VIEW, DROP VIEW, CREATE
    TABLE AS, DROP TABLE, INSERT and COPY are supported so far
```

Tables come from Python instead: pass them to `pm.sql` as keyword arguments or name them as
variables of the caller, as [SQL from Python](../user-guide/sql-from-python.md) describes. A keyword
argument may also be the path of a [Parquet](../formats/parquet.md) or [CSV](../formats/csv.md)
file.

## Parameters

`$1`, `$2` and so on are parsed, but values cannot be bound yet, so a query that uses one is an
error:

```{doctest}
>>> pm.sql("SELECT $1")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: parameter $1 has no value, because
    parameters are not supported yet; write the value in the query
```

## Differences from PostgreSQL

- One statement per call. `CREATE VIEW`, `DROP VIEW`, `CREATE TABLE AS`, `DROP TABLE`, `INSERT INTO` and
  `COPY` need a [connection](../user-guide/connections.md) (see [views](views.md), [create-table-as](create-table-as.md),
  [DROP TABLE](drop-table.md), [INSERT](insert.md) and
  [COPY](copy.md)); `pm.sql` refuses them because it has none. No other DDL, DML or transaction statements;
  PostgreSQL accepts all of them. Tables are registered from the host language, not created in SQL.
- No positional parameters yet.
