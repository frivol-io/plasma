# Lowering SQL

`plasma.sql.plan_query(source, catalog)` parses one `SELECT` and returns its
[logical plan](logical-plan.md). It fails with a `SyntaxError` or a `BindError`; both have a message and the
span it is about. `lower` does the same for a parsed statement. The code is in
`pkg/frontend/sql/lower.blood`.

## From clauses to nodes

A full query becomes these nodes, from the input up. Clauses that are not there add no node.

| Node | From |
|---|---|
| `Scan`, `Join` | `FROM`. Scans read every column, and projection pushdown removes the unused ones |
| `Project` above the plan of the subquery | a subquery in `FROM`. It gives the columns their new names |
| `Filter` | `WHERE` |
| `Aggregate` | `GROUP BY`, and all aggregates in the query |
| `Filter` | `HAVING` |
| `Project` | the select list, then `ORDER BY` expressions that are not in it |
| `Aggregate` | `DISTINCT` |
| `Sort` | `ORDER BY` |
| `Limit` | `LIMIT` and `OFFSET` |
| `Project` | drops the extra `ORDER BY` columns, if there are any |

The physical planner recognises a `Limit` above a `Sort` as a top-N, so the last `Project` is above both.

`FROM a, b WHERE a.x = b.x` becomes a `Join` without a condition below a `Filter`. Lowering does not move
conditions; that is the optimizer's work.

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

## Names

Bound expressions do not keep how a column was written, so output names come from the syntax tree.
[SELECT](../sql/select.md) describes them, and which names `GROUP BY` and `ORDER BY` accept.

## Subqueries in FROM

`from_clause` in `sources.blood` builds the names and the plan of `FROM` together. For a subquery it calls
`lower_query`, so lowering recurses once per level of nesting. The parser allows 50 levels, because a deeper
query would run out of stack.

## Limits

Short text can ask for a large plan, so these are errors:

| Limit | Reason |
|---|---|
| 200,000 columns in the select list and `ORDER BY` | `SELECT *, *, *` multiplies |
| 2,000,000 nodes in those expressions | a column merged by many `FULL JOIN`s is a long expression |
| 2,000,000 columns in all joins together | each `Join` holds a description of all its columns |

## TPC-H

`tpch_tests.blood` lowers the queries that need nothing Plasma lacks: 1, 3, 5, 6, 10, 12, 13, 14
and 19. Queries 5, 6, 10, 12 and 14 add an interval of months or years to a date, which the binder
refuses, so the tests write the resulting date.
