# Lowering SQL

`plasma.sql.plan_query(source, catalog)` parses one `SELECT` and returns its
[logical plan](logical-plan.md). It fails with a `SyntaxError` or a `BindError`; both have a message and the
span it is about. `lower` does the same for a parsed statement. The code is in
`pkg/frontend/sql/lower.blood`.

## Statements and views

`parse_statement` accepts the DDL and DML statements besides a query: `CREATE` and `DROP` of
tables, views and schemas, `ALTER ... RENAME`, `INSERT INTO` and `COPY`. `plan_statement(source, catalog, views)` lowers any of them
to a `StatementPlan` (`pkg/frontend/sql/statement.blood`): a query's plan, the view to store, the names to
drop, the plan of a `CREATE TABLE AS`, the plan whose rows an `INSERT` appends, or the plan and file of a
`COPY`. `EXPLAIN` is refused there, because it shows plans instead of running them.

`INSERT INTO name [(columns)] source` lowers its `VALUES` or query, then `append_plan` projects it onto
the table's columns in their order — the listed columns by position, the rest as NULL — converting each value
to its column's type with an assignment cast. `COPY table [(columns)] TO 'file'` lowers to a scan of those
columns; `COPY (query) TO 'file'` to the query's plan; `COPY table FROM 'file'` keeps the path and options
and lets the session read the file and append it like an `INSERT`. The session (`pkg/bindings/capi/session.blood`)
runs all of them: appending to a table extends its batches in memory or rewrites its file, and `COPY` reads or
writes a local CSV or Parquet file.

`with_targets` in `with.blood` asks the caller's `Views` whether a table name is a view, unless a `WITH` entry of the same
name shadows it. Like a `WITH` entry, each reference gets a copy of the view's plan, with the view's columns.

A session keeps a view as the text of its `CREATE VIEW` statement (`pkg/bindings/capi/views.blood`).
`Statement.table_names` gives the names that a statement reads. The session plans the views among them, each after the
views that it reads, and then the statement. So a view follows its tables. The same names say which views read a table
that is dropped or renamed.

## From clauses to nodes

A full query becomes these nodes, from the input up. Clauses that are not there add no node.

| Node | From |
|---|---|
| `Scan`, `Join` | `FROM`. Scans read every column, and projection pushdown removes the unused ones |
| `Project` above the plan of the subquery | a subquery in `FROM`. It gives the columns their new names |
| `Filter` | `WHERE` |
| `Aggregate` | `GROUP BY`, and all aggregates in the query |
| `Filter` | `HAVING` |
| `Window` | window functions, one node for all calls with the same `PARTITION BY` and `ORDER BY` |
| `Project` | the select list, then `ORDER BY` expressions that are not in it |
| `Aggregate` | `DISTINCT` |
| `Sort` | `ORDER BY` |
| `Limit` | `LIMIT` and `OFFSET` |
| `Project` | drops the extra `ORDER BY` columns, if there are any |

The physical planner recognises a `Limit` above a `Sort` as a top-N, so the last `Project` is above both.

`FROM a, b WHERE a.x = b.x` becomes a `Join` without a condition below a `Filter`. Lowering does not move
conditions; that is the optimizer's work.

## Set operations

The syntax tree keeps a chain such as `a UNION b INTERSECT c` in the order it is written, and lowering decides
how it groups. A query in parentheses is only a node of its own if the parentheses matter. Each `SELECT` is
lowered as above. `ORDER BY`, `LIMIT` and `OFFSET` at the end go above the last operation.

| SQL | Nodes |
|---|---|
| `UNION ALL` | `Union` |
| `UNION` | `Aggregate` with every column as a group, above a `Union` |
| `INTERSECT`, `EXCEPT` | `Intersect`, `Except` |

A `SELECT` in a set operation leaves an untyped `NULL` or string without a type, so that the other side can
give it one. With `DISTINCT`, `GROUP BY` or `ORDER BY` it becomes text first, as in PostgreSQL.

## Grouping

`plasma.plan.Grouping` splits expressions into an `Aggregate` and what is computed above it. It searches
each expression from the top and replaces the first part that equals a group, or else is an aggregate, by a
column of the `Aggregate`. A column that is left has no single value in the group, which is the error
`UngroupedColumn`. Finding a part takes a hash lookup, so a query with thousands of groups and aggregates
stays fast.

Expressions are compared after binding. `GROUP BY x` therefore covers `t.x` and `X`, but `a + b` and `b + a`
are different, as in PostgreSQL.

`HAVING` without groups or aggregates, as in `SELECT 1 HAVING TRUE`, still needs one row, and an
`Aggregate` cannot be without columns. It gets a `count(*)` that nothing uses.

## Window functions

`with_windows` in `bind_window.blood` takes the window calls out of the select list and `ORDER BY`, puts them in `Window` nodes and
replaces each by a column. In a grouped query this happens after `Grouping`, so partition keys, order keys and
arguments can use aggregates. Named windows are resolved during binding. Each is also checked if no call uses it.

## Names

Bound expressions do not keep how a column was written, so output names come from the syntax tree.
[SELECT](../sql/select.md) describes them, and which names `GROUP BY` and `ORDER BY` accept.

## Subqueries in FROM

`from_clause` in `sources.blood` builds the names and the plan of `FROM` together. For a subquery it calls
`lower_query`, so lowering recurses once per level of nesting, as it does for a query in parentheses in a set
operation. The parser allows 50 levels of both together, because a deeper query would run out of stack.

## WITH

`with_targets` in `with.blood` decides before lowering what each table name stands for. It compares positions in the
text: the innermost query around the name that has a `WITH` entry of that name, and that entry must come first.
`lower_ctes` then lowers each entry once, and each reference gets a copy of its plan.

With `RECURSIVE`, `lowering_order` in `recursive.blood` puts the entries in an order in which each one comes after
those it uses, and refuses entries that refer to each other. An entry that refers to itself goes through
`recursive_query`. It splits the set operations at the last `UNION`, lowers the part before it, and then the
part after it, where the name stands for a `LastRound` node. Both become the inputs of a `Recursive` node. `refused_place`
checks where the reference is.

## Subqueries in expressions

Binding an expression with a subquery lowers the subquery and puts a *placeholder* in its place: an outer column with
a new id. The subquery itself goes to `Lowering.found`. When the whole expression is bound, `subqueries.blood` adds
an [`Apply`](logical-plan.md#nodes) for each one and replaces the placeholders:

- `WHERE`, and `ON` of an inner join, are split at `AND`. A part that is only `EXISTS`, `IN` or `ANY` becomes a `Semi`
  apply, and `NOT` of one an `Anti` apply. If a null can make `IN` or `ANY` unknown, `NOT` needs the value instead.
- Everywhere else the value is a column of a `Single` apply. For `EXISTS` that is `count(*) > 0`. `x IN (query)`
  counts the matches, and if nulls are possible also the rows and the rows that are not null, and is a
  `CASE` over these counts. `x op ALL (query)` is `NOT` of `ANY` with the opposite comparison.

A `Single` apply gets a condition if the subquery is below `AND`, `OR`, `CASE` or `coalesce`, so that it cannot raise
an error for rows where its value does not matter. For `a OR (SELECT ...) > 1` that is `a IS DISTINCT FROM TRUE`.

In a grouped query, the subqueries in groups and in arguments of aggregates run below the `Aggregate`, and the others
above it. `HAVING` comes before the select list, so subqueries there only run for groups that are kept.

## Limits

Short text can ask for a large plan, so these are errors:

| Limit | Reason |
|---|---|
| 200,000 columns in the select list and `ORDER BY` | `SELECT *, *, *` multiplies |
| 2,000,000 nodes in those expressions | a column merged by many `FULL JOIN`s is a long expression |
| 2,000,000 columns in all joins together, and the same for subqueries | each `Join` and `Apply` holds a description of all its columns |
| 2,000,000 nodes in the conditions of subqueries | each repeats the expressions before it |
| 200,000 nodes in the copies of common table expressions and views | each may use the one before it twice |

## TPC-H

`tpch_tests.blood` lowers queries 1, 3, 5, 6, 10, 12, 13, 14 and 19. Those with subqueries are in
`tests/golden/explain`: 2, 4, 7, 8, 9, 11, 16, 17, 18, 20, 21, 22, and 15 without `WITH`. Queries 5, 6,
10, 12 and 14 add an interval of months or years to a date, which the binder refuses, so the tests write the
resulting date.
