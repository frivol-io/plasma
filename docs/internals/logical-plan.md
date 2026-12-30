# Logical plan

A `Plan` (`pkg/planner/plan`) is a tree of operations. SQL and the DataFrame API both build it, the
optimizer rewrites it, and the physical planner turns it into pipelines. Its expressions are always
[bound](expressions.md): they refer to the columns of the node's input by position.

## Nodes

`op()` says what a node does, `inputs()` returns the plans below it, and `schema()` returns its output
columns, each with a name, a type and whether it can be null.

| `Operation` | Inputs | Output columns |
|---|---|---|
| `Scan` | none | the chosen `columns` of the table |
| `Values` | none | one per value in a row, at the common type of all rows |
| `Filter`, `Sort`, `Limit` | 1 | those of the input |
| `Project` | 1 | one per expression |
| `Aggregate` | 1 | the groups, then the aggregates |
| `Window` | 1 | those of the input, then the calls |
| `Join` | 2 | left, then right; only left for `Semi` and `Anti`, only right for `RightSemi` and `RightAnti` |
| `Apply` | 2 | as the `Join` of its kind |
| `Union` | 1 or more | names from the first input, at the common type of all inputs |
| `Intersect`, `Except` | 2 | the same as for `Union` |
| `Recursive` | 2 | those of the first input |
| `LastRound` | none | those of the first input of its `Recursive` |

A scan names its table with a string, `source`. Whoever builds the plan decides what that string means.

A scan can also have a `filter`. Rows for which it is not true are not needed, so the source may leave them out,
but it does not have to. A `Filter` above the scan therefore stays. The filter refers to columns by their
position in `table`, not in `columns`. The optimizer [fills it in](optimizer.md#scans).

`Union` keeps duplicates. `Intersect` and `Except` return a row once if `distinct` is set. Otherwise they
return `min(m, n)` and `max(m - n, 0)` copies of a row that is `m` times in the first input and `n` times in
the second. Rows are equal if `GROUP BY` puts them in one group, so nulls equal each other.

A `Recursive` returns the rows of its first input. Then it runs its second input in rounds. In each round the `LastRound`
nodes with the same `id` inside the second input return the rows of the round before, and the new rows are part of the
result. It ends after a round without rows, and there is at least one, as in PostgreSQL. With `distinct`, a row that is equal to an earlier one is dropped and the
next round does not see it. The first input decides the types: if the common type of both inputs is another one, the
node is refused.

All calls of a `Window` have the same partition keys and order. Their frames can differ. Calls with another window need a
`Window` node of their own.

Other SQL constructs are combinations of these nodes:

| SQL | Plan |
|---|---|
| `SELECT DISTINCT`, `UNION` without `ALL` | `Plan.distinct`: an `Aggregate` with every column as a group |
| `CROSS JOIN` | `Join` of kind `Inner` without a condition |
| `USING`, `NATURAL` | `Join` with a condition; a merged column is an [expression over both sides](binder.md#scopes) |
| `FROM (...) AS t (a, b)` | `Plan.rename`: a `Project` that renames the columns |
| `HAVING` | `Filter` above the `Aggregate` |
| `sum(a) + 1` | `Project` above the `Aggregate`, which only holds the calls themselves |
| `SELECT` without `FROM` | `Project` above `Values` with one row and no columns |

An `Apply` runs its right input for each left row, and is how a subquery
[starts](sql-lowering.md#subqueries-in-expressions). The right input can use *outer* columns: a `BoundColumn` with `outer` set, whose `index` is the `id` of one of
the `params` of an `Apply` above. Each `param` is an expression over the left row. The kinds are `Semi`, `Anti` and
`Single`, and a condition of `Single` reads only the left row: if it is not true, the right input does not run and its
columns are null. The [optimizer](optimizer.md#subqueries) replaces every `Apply` with joins before anything else, so its
other rules and the executor never see one.

A `Single` join is a left join that raises an error when a left row has more than one match.

`Plan.empty` is a relation with columns but no rows, for example to replace `WHERE FALSE`.

## Nullability

- `Left` and `Single` make the right columns nullable, `Right` the left ones, and `Full` both.
- A `Union` or `Values` column is nullable if it is in any input or row, an `Intersect` column if it is in
  both inputs, and an `Except` column if it is in the first.
- Every column of a `Recursive` and its `LastRound` is nullable.
- An `Aggregate` without groups returns one row even if its input is empty. Its aggregates are
  therefore nullable, except those with the null rule `Never`, such as `count`. With groups, every group
  has at least one row. A rule that removes the last constant group must not leave an `Aggregate`
  without groups, because that returns a row for empty input.

## Names

A projected column keeps its qualifier, so `ORDER BY t.a` still works above it. An alias has none.
Without an alias a column gets the name PostgreSQL would give it: the function's name, the name inside a
`CAST` or `CASE`, or `?column?`. Names may repeat, because references use positions.

## Checks

Every constructor goes through `Plan.from_parts`, which works out the schema and refuses:

- a `Filter` or `Join` condition that is not boolean
- a reference to a column the input does not have, or that has another type
- aggregate calls outside `Aggregate`, and anything but an aggregate call as an aggregate
- inputs or rows with different numbers of columns, or without a common type

`Union`, `Intersect`, `Except`, `Recursive` and `Values` cast to the common type, so the executor always sees equal types.
References take their nullability from the input.

A column can have the type `unknown`, as in `SELECT NULL`. `Union`, `Intersect` and `Except` give it a type from
the other inputs.
Anywhere else, whoever builds the plan must cast it, usually to `text`.

## Rewriting

`walk`, `contains` and `rewrite` work on plans as they do on expressions, and need no recursion for
deep plans. `rewrite` builds each node again from its new inputs, so schemas and nullability stay right.
What replaces a plan must have the same number of columns with the same types. A rule that removes
columns therefore has to replace the parent and the child together.

`into_parts` takes a node apart and `from_parts` puts one together.

`settle` applies a change until nothing is left to change, and skips the parts it already finished. The
[optimizer](optimizer.md) is built on it. `rewrite_exprs` changes the expressions of one node.

`outline` prints a plan or an expression down to a given depth.

## JSON

`Plan.to_json` serializes a plan, and every expression in it, to versioned JSON, and `Plan.from_json`
reads it back; `BoundExpr.to_json` and `BoundExpr.from_json` do the same for one expression. See
[Plan JSON](plan-json.md).
