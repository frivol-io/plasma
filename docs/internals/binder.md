# Binder

The binder resolves names, picks functions and checks types. It turns what a user wrote into
[bound expressions](expressions.md).

| Part | Package | Used by |
|---|---|---|
| Table lookup, scopes, functions, suggestions, `Expr.bind` | `pkg/planner/plan` | SQL and the DataFrame API |
| `from_clause`, `bind_expr`, `bind_type`, `bind_subquery`: the same for the SQL syntax tree, with a position for every error | `pkg/frontend/sql` | SQL |

Both call `bind_op`, which binds one node whose arguments are bound. The binder does not build plans, and
does not check that columns outside aggregates are grouped; [lowering](sql-lowering.md) does both for SQL.

## Tables

The caller implements the `Catalog` trait. `find_table` returns a `Table`: its full name, the `source`
that a scan uses, and its columns. It can fail with its own `NameError`, for example to list the places
it searched. `table_names` provides the names for suggestions and is only called after an error.
`MemoryCatalog` holds tables in memory.

## Scopes

A `Scope` holds the names an expression can use. `Scope.table` starts one, and `cross`, `join`,
`join_using` and `alias` combine them with the rules of PostgreSQL 16:

- Bare names see the columns that `SELECT *` returns. Two matches are an error.
- `t.a` sees all columns of `t`, also those that `USING` merged.
- An alias on a table hides the table's name. An alias on a join hides everything inside it.
- A `USING` alias names only the merged columns.
- Two tables may share a name if their schemas differ; the bare name `t` in `t.a` is then ambiguous.

A bound column's position counts the columns of all tables in `FROM`, from left to right, whatever the
joins do with them. That is what a tree of `Join` nodes over full scans returns, so joins need no
`Project`, and projection pushdown removes what nobody uses. A merged column is an expression over the two
originals:

| Join | Merged column |
|---|---|
| `INNER`, `LEFT` | the left column |
| `RIGHT` | the right column |
| `FULL` | `coalesce(left, right)` |

If the types differ, it is cast to their common type; an inner join then prefers the side that needs no
cast.

`Scope.join` gives the condition a scope of its two sides only, and makes columns nullable for an outer
join after the condition is bound. Positions in a condition therefore count from the start of that join, as
`Join` expects.

A column that a subquery does not find in its own scope is looked up in the scopes of the queries around it, from the
inside out. The first scope that has the table, or the bare name, decides. The result is an *outer* column,
which the [subquery](sql-lowering.md#subqueries-in-expressions) gets as a parameter.

A scope finds a name in logarithmic time, and joining costs the size of the right side, except for
`USING` and outer joins, which visit all columns so far. The number of columns and the size of merged
columns are limited, so that a short query cannot use up memory.

## Functions

`function.blood` lists the functions with their parameter types, result type and `NullRule`. Being in the
list means that a call can be checked and planned. Whether the executor has it is a separate question:
[the executor](execution.md#expressions) refuses a call it cannot run before it reads data. Add a function
only if its types and nulls are exactly known, and add it to [functions](../sql/functions.md) too.

## Errors

`NameError` and `TypeError` have a message; a `NameError` also says which part of the name is wrong, so the
front end can point at it. `BindError` in `plasma.sql` adds the span.

Suggestions compare names without case, by edit distance with a limit of a third of the name and at
most 3, and then by whether a name contains what was written. Only an error pays for the search, and a
name longer than 128 bytes is not compared.

## Text that becomes another type

`DATE '1998-12-01'`, and a quoted string next to a date, become a `Cast` of the text. The binder does not
parse it, so `DATE 'x'` is an error only when the cast runs. PostgreSQL refuses it at this stage.
`INTERVAL '90' DAY` is different: a cast does not know its unit, so the binder turns it into a literal.
