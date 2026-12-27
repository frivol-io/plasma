# Optimizer

`optimize(plan, rules, trace)` (`pkg/planner/optimizer`) applies rules to a [logical plan](logical-plan.md)
until none of them changes it. `default_rules()` lists the rules Plasma runs.

## Adding a rule

1. Write the rule in a new file in `pkg/planner/optimizer`. `merge_limits.blood` is an example.
2. Add it to the list in `rules.blood`.
3. Test it in a `*_tests.blood` file next to it.

A rule is a name and a function. The function gets a node and returns `Unchanged` with that node, or
`Changed` with what replaces it. There are three kinds:

| Constructor | The function gets | Use it for |
|---|---|---|
| `Rule.expr` | one expression and its arguments | simplifying expressions |
| `Rule.node` | one plan node and everything below it | replacing a node, alone or together with its inputs |
| `Rule.whole` | the whole plan | decisions that depend on the nodes above, such as which columns are used |

A rule must:

- return the same rows, and the same number and types of columns. The optimizer checks the columns,
  and that the names the query returns stay the same. It cannot check the rows.
- return `Changed` only if it changed something, and `Unchanged` only with the node it was given.
- look only at what it was given. The result may not depend on anything else.
- not call itself for each level of the plan, because plans can be very deep. Use `walk`, `contains`
  and `rewrite`.
- take a bounded number of steps down the plan per call if it is a `Rule.node` or `Rule.expr`. They run
  on every node, so searching the whole subtree each time makes deep plans slow.

The function cannot capture variables or use `fails`. It returns a `Result`, which `try` makes from a
function that can fail: `Rule.node("merge_limits", { move p => try merge_limit(move p) })`.

## Simplifying expressions

These rules make expressions cheaper before other rules look at them:

| Rule | What it does |
|---|---|
| `fold_constants` | computes operations on literals, and makes an operation on `NULL` null |
| `simplify_booleans` | `x AND TRUE`, `x = TRUE`, `NOT (a < b)`, `IS NULL` on a column that is never null |
| `simplify_cases` | leaves out `CASE` branches that no row takes, and those after one that every row takes |
| `remove_redundant_casts` | leaves out casts to the type a value already has, including precision, scale and time zone, and casts to a wider integer type inside another cast |
| `simplify_conditions` | removes filters that are always true, and makes a filter or inner join that is never true an empty relation |

They follow these principles:

- **One implementation.** `evaluate` runs the [kernels](kernels.md) on arrays of one row, so folding and
  execution give the same values.
- **Errors belong to rows.** `1 / 0` stays in the plan. The query fails only if a row reaches it, not when
  the table is empty or a `CASE` skips it. PostgreSQL reports such an error while planning.
- **Errors are not hidden.** An operand that could raise stays, even when the result is known:
  `1 / x > 0 AND FALSE`, `1 / x + NULL`. PostgreSQL drops both. `may_fail` lists the operations
  that never raise; anything else counts as one that could, and so does an expression of more than 100
  nodes.
- **Rows nobody reads are not computed.** An empty relation replaces a filter together with its input, so
  an error in the input does not appear. PostgreSQL does the same.
- **Only what holds for every value.** `x = x` and `x * 0` stay because of nulls and `NaN`.

Outer joins with a condition that is never true stay, because they still return rows. So does an
`Aggregate` above an empty relation.

These have no kernel yet, so expressions with them stay as they are: a minus sign in front of a value,
`LIKE`, functions, date and interval arithmetic, comparing decimals or booleans, and casts from or to
decimals, times, intervals and `timestamp with time zone`. An operation on a `NULL` literal does not need
a kernel and becomes null. When one of these gets a kernel, add it to `evaluate.blood`.

## Order

Inputs come before the nodes above them, and a node's expressions before the node itself. At each node the
rules are tried in the order of the list. After a change the new nodes are visited again, starting with
the first rule. Finished parts of the plan are skipped, so a change does not cost another pass over the
whole plan.

`Rule.whole` rules run once the others have nothing left to do. If one changes the plan, the others get
the new nodes, and then all `Rule.whole` rules run again. Such a rule should do all its work in one
call, because there are at most 10 of these rounds.

## Rules that undo each other

The number of changes is limited to 1000 plus 100 for each plan and expression node. When the rules reach
the limit, or the 10 rounds, the optimizer stops and returns the plan it has, which is still correct.
`Optimized.unfinished` then names the rules that made the last changes. Callers should not ignore it: it
nearly always means two rules undo each other.

A rule that fails, or changes the columns, stops the query with an error that names the rule. If only
the names of the returned columns differ, the error does not say which rule did it.

## Trace

With `trace` set, `Optimized.trace` has one `Step` per change, in order: the rule's name and the changed
node before and after. A step shows 4 levels of the plan or expression, or 50 for a `Rule.whole`, and at
most 4000 bytes of each. After 1000 steps the trace only counts the rest, in `omitted`. Without `trace`
nothing is printed or copied for it.
