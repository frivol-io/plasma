# Optimizer

`optimize(plan, rules, trace)` (`pkg/planner/optimizer`) applies rules to a [logical plan](logical-plan.md)
until none of them changes it. `default_rules()` lists the rules Plasma runs. `optimize_with(plan, statistics, trace)`
runs those, and also [orders joins](#ordering-joins). Queries should go through that one.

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
| `Rule.stats` | the whole plan and what the caller knows about the tables | answering a node from the tables' own statistics, such as a Parquet footer |

A rule must:

- return the same rows, and the same number and types of columns. The optimizer checks the columns,
  and that the names the query returns stay the same. It cannot check the rows.
- return `Changed` only if it changed something, and `Unchanged` only with the node it was given.
- look only at what it was given. The result may not depend on anything else. A `Rule.stats` may read the
  statistics it is given, but only those that a source marked as exact, because a caller's guess may be wrong.
- not call itself for each level of the plan, because plans can be very deep. Use `walk`, `contains`
  and `rewrite`.
- take a bounded number of steps down the plan per call if it is a `Rule.node` or `Rule.expr`. They run
  on every node, so searching the whole subtree each time makes deep plans slow. `Rule.whole` and
  `Rule.stats` run once per round on the whole plan, so they may walk all of it.

The function cannot capture variables or use `fails`. It returns a `Result`, which `try` makes from a
function that can fail: `Rule.node("merge_limits", { move p => try merge_limit(move p) })`.

## Subqueries

`decorrelate` replaces each [`Apply`](logical-plan.md#nodes) with joins, so that a subquery runs once and not once for each
row. It runs before the rules, which therefore work on subqueries like on any other join. It starts with the innermost
subquery.

A right input without outer columns only needs a `Join` of the same kind. Otherwise `pulled` goes through the right input
from the bottom up and moves each condition that uses an outer column to the top, where it becomes part of the join's
condition. So `WHERE EXISTS (SELECT 1 FROM b WHERE b.x = a.x)` is a semi join on `b.x = a.x`.

- An `Aggregate` also groups by the columns that are compared with the outer row. `(SELECT max(b.y) FROM b WHERE b.x = a.x)`
  becomes a left join on `max(b.y)` grouped by `b.x`.
- Without `GROUP BY`, an aggregate returns a row even for no input. For a left row without a group the count is 0 and
  other aggregates are null, so a `Project` puts `coalesce(count, 0)` above the join. What the subquery does above
  the aggregate moves above the join too.
- A `Window` also partitions by those columns, because a left row must only see its own rows. Its calls stay below the join.
- Some conditions cannot move, such as `b.x < a.x` below an aggregate, an outer column in a select list, or a
  condition below one branch of a `UNION`, `INTERSECT` or `EXCEPT`. Then `asked_for` joins the subquery's rows to
  the distinct values of the left rows, which makes them ordinary columns. The left input is then in the plan twice.

Errors follow the [rules below](#conditions-that-can-raise-an-error). A calculation that may fail must not see rows of the
subquery that belong to no left row. If a condition moved away from below it, it also needs `asked_for`. There are two
exceptions:

- A subquery, or a part of one, that uses no outer column runs once, even if no row needs it. Its errors are reported.
- A hash join computes both sides of an equality once for each row, also if the other input is empty.

These are refused with an error:

- `LIMIT` and `OFFSET` in a subquery with outer columns.
- `FULL JOIN` in or above the part of a subquery that uses outer columns.
- A `Recursive` whose inputs use outer columns.
- Plans that need the left input twice if that has a `LIMIT`, adds up floating-point numbers or has a window function
  whose result depends on the order of ties, because the two copies could give different rows.
- Plans with more than 20,000 copied nodes. Subqueries in a row could otherwise double the plan each time.

## Simplifying expressions

These rules make expressions cheaper before other rules look at them:

| Rule | What it does |
|---|---|
| `fold_constants` | computes operations on literals, and makes an operation on `NULL` null |
| `simplify_booleans` | `x AND TRUE`, `x = TRUE`, `NOT (a < b)`, `IS NULL` on a column that is never null |
| `simplify_cases` | leaves out `CASE` branches that no row takes, and those after one that every row takes |
| `remove_redundant_casts` | leaves out casts to the type a value already has, including precision, scale and time zone, and casts to a wider integer type inside another cast |
| `simplify_arithmetic` | `x + 0`, `x - 0` and `x * 1` become `x`, and `x * 0` becomes `0`, but only for exact numbers: in floats `-0.0 + 0.0` is `0.0` and `NaN * 0` is `NaN`. `x * 0` also needs an `x` that is never null and cannot raise, so that dropping it hides neither |
| `factor_conditions` | takes parts that both sides of an `OR` share out of it: `(a AND b) OR (a AND c)` becomes `a AND (b OR c)` |
| `simplify_conditions` | removes filters that are always true, and makes a filter or inner join that is never true an empty relation. Comparisons of one column with literals of its type, such as `a > 5 AND a < 3` or `a = 1 AND a = 2`, are never true when two of them allow no common value; text and booleans only count `=` |

They follow these principles:

- **One implementation.** `evaluate` runs the [kernels](kernels.md) on arrays of one row, so folding and
  execution give the same values.
- **Errors belong to rows.** `1 / 0` stays in the plan. The query fails only if a row reaches it, not when
  the table is empty or a `CASE` skips it. PostgreSQL reports such an error while planning.
- **Errors are not hidden.** An operand that could raise stays, even when the result is known:
  `1 / x > 0 AND FALSE`, `1 / x + NULL`. PostgreSQL drops both. `may_fail` lists the operations
  that never raise; anything else counts as one that could, and so does an expression of more than 100
  nodes. `factor_conditions` changes the order of the parts, so it only runs if none of them can raise.
- **Rows and columns nobody reads are not computed.** An empty relation replaces a filter together with its
  input, so an error in the input does not appear. PostgreSQL does the same.
- **Only what holds for every value.** `x = x` stays because of nulls, and `x * 0` stays unless `x` is an
  exact number that is never null and cannot raise, because of nulls and `NaN`.

Outer joins with a condition that is never true stay, because they still return rows. So does an
`Aggregate` above an empty relation.

These are not folded yet, so expressions with them stay as they are: `LIKE`, functions, date and interval
arithmetic including a minus sign in front of an interval, comparing booleans, and casts from or to times, intervals and `timestamp with time zone`. An operation on a `NULL` literal does not need a kernel
and becomes null. Add an operation to `evaluate.blood` once it has a kernel.

## Removing redundant nodes

| Rule | What it does |
|---|---|
| `flatten_unions` | a `Union` whose input is itself a `Union` returns the inner inputs instead, in their order |
| `collapse_sorts` | a `Sort` directly over a `Sort` becomes one `Sort` over the inner input: the outer keys, then the inner keys whose expression the outer keys do not already have |
| `repeated_sort_keys` | a sort key that repeats an earlier key with the same direction and the same nulls is dropped |

`collapse_sorts` relies on the sort being [stable](kernels.md#sorting): rows the outer keys tie keep the
order the inner sort gave them, which is the order the added keys give. A key whose expression the outer
sort already has ties exactly where the outer sort ties, so it decided nothing, whatever its direction or
nulls. A `Limit` between two sorts keeps them apart, because it would pick other rows.

## Moving filters down

`push_filters` splits a condition at its `AND`s and moves each part as far down as it can go.
`push_join_conditions` does the same for the parts of a join's condition that read only one input.

| Node below the filter | What moves below it |
|---|---|
| `Sort`, `Union` | everything |
| `Project` | everything, with columns replaced by their expressions. A condition that would grow past 200 nodes stays |
| `Intersect`, `Except` | parts that cannot raise. They move into both inputs |
| `Filter` | parts that cannot raise. If neither filter can raise, they become one |
| `Aggregate` | parts that read only the groups |
| `Window` | parts that read only partition keys that are plain columns |
| `Join` | see below |
| `Limit` | nothing, because it would pick other rows |
| `Recursive` | nothing, because a later round can need a row that the filter drops |

Below an `Aggregate`, `Window`, `Intersect` or `Except`, a `real` or `double precision` column only moves as a direct
operand of a comparison, `BETWEEN`, `IN` or `IS NULL`. `0.0` and `-0.0` are one group, but `CAST(x AS text)` tells them apart.

For a join it depends on the kind. "Left" means parts that read only the left input:

| Join | From a filter above it | From its own condition |
|---|---|---|
| inner | left, right, and the rest into the join's condition | left, right |
| left, single | left | right |
| right | right | left |
| full | nothing | nothing |
| semi | left | left, right |
| anti | left | right |
| right semi | right | left, right |
| right anti | right | left |

A part above an inner join that reads both inputs goes into the join's condition, and what it says about one
input alone goes into that input as well. Of an `OR`, that is the `OR` of what each branch says about the
input, and only if every branch says something; of an `AND`, whatever either side says. So
`(n1.n_name = 'FRANCE' AND n2.n_name = 'GERMANY') OR (n1.n_name = 'GERMANY' AND n2.n_name = 'FRANCE')` stays in
the join and also leaves `n1.n_name = 'FRANCE' OR n1.n_name = 'GERMANY'` on `n1` and the same on `n2`, and Q19
filters `part` and `lineitem` before it joins them. Every row that meets the part meets what it says about one
input, so this only applies to parts that cannot raise, and only once: from then on the part is in the join's
condition, where `push_filters` does not see it again.

A side that the join fills with nulls accepts nothing from above, because the filter also has to see those
nulls. A side whose rows are returned without a match accepts nothing from the join's condition, because
the condition only decides what matches. A filter part that cannot raise moves into the right input of a
right semi or right anti join, because it returns right rows.

### Outer joins that a filter narrows

`simplify_outer_joins` runs before `push_filters`. A filter part *rejects nulls* of a side when it is null or
false for every row in which all columns of that side are null: replace those columns with `NULL`, fold the
constants, and see if the result is `NULL` or `false`. `b.y > 9` and `a.x = b.x` reject nulls of `b`;
`b.y IS NULL`, `COALESCE(b.y, 0) = 0` and `b.y > 9 OR a.x = 1` do not.

| Join | The filter rejects nulls of | Becomes |
|---|---|---|
| left | right | inner |
| right | left | inner |
| full | left | left |
| full | right | right |
| full | both | inner |

The rows the join filled with nulls are exactly the rows the filter drops, so nothing else changes, and the
filter's parts can then move down as the new kind allows.

A left join under a filter with `b.k IS NULL`, where a part of the join's condition rejects nulls of `b.k`
alone (such as `a.k = b.k`, but not `a.k IS NOT DISTINCT FROM b.k`), returns only the left rows without a
match: a match always has a value in `b.k`. It becomes an anti join under a projection that adds `NULL` for
each column of `b`, with the filter above. A right join with `a.k IS NULL` becomes a right anti join the same
way. This is how `LEFT JOIN ... WHERE b.k IS NULL`, a common way to write `NOT EXISTS`, gets the anti join.

`FROM a, b WHERE a.x = b.x` therefore becomes a join on `a.x = b.x`, and each equality ends up in the lowest
join that has both sides. These rules do not change the order of the
tables. `FROM a, b, c WHERE a.x = c.x AND b.y = c.y` still joins `a` and `b` without a condition until the joins
are [ordered](#ordering-joins).

`push_semi_joins` does change the order of joins: a semi or anti join above an inner join moves below it when
its condition reads only one side of that join and cannot raise an error, so the side it filters shrinks before
the join runs. A projection of plain columns between them, such as the one `order_joins` adds, moves above the
semi join when it does. Q18's `IN (subquery)` then applies to `orders` before the other joins.

`copy_key_filters` copies filters across a join's keys. A row only matches `a.k = b.k` when both keys are the
same value, so `WHERE l_orderkey < 100` also holds for `o_orderkey` in every row that matches, and `orders`
can skip the rows and row groups that fail it. A copy goes to each side that accepts parts of the join's
condition in the table above, so never to a side whose rows are returned without a match. It is made only:

- for keys that are plain columns of the same type, joined with `=`;
- for comparisons of the key with values: `=`, `<>`, `<`, `<=`, `>`, `>=`, `BETWEEN` and `IN`, which cannot
  raise an error and give one result for equal values;
- into a column that no filter speaks about yet, below plain columns of projections, sorts, filters and joins.
  A copy that could move below an aggregate, window, union or computed column, where the rule does not look,
  or that another rule changes, would be made again on the next visit.

Filters found below other joins count too, so `a.k = b.k AND b.k = c.k` takes a filter on `a.k` to `c.k`.

### Conditions that can raise an error

A moved condition must not see rows it did not see before, or `WHERE a.n <> 0 AND 1 / a.n > 0` could fail
in a query that worked. A part that `may_fail` therefore stays above joins, `Intersect`, `Except` and other
filters, with these exceptions:

- It moves below a `Sort`, `Union`, `Project` or, if it reads only the groups, an `Aggregate`. It sees the same
  values there.
- It moves to the left input of a left join and the right input of a right join, which return every row.
- `a.x = b.y + 1` above a join without a condition becomes that join's condition if there is no other
  equality. It was already computed for every pair. A hash join computes `b.y + 1` once per row, so it can
  also raise when the other input is empty.

Moving a filter down can hide an error, because an expression above it gets fewer rows.

### Scans

A filter that reaches a `Scan` stays directly above it. `hand_filters_to_scans` also copies it into the scan, so
that a source can skip data in which no row meets it. The source decides what it can use.
[Parquet files](execution.md#filters-as-parquet-conditions) do; tables in memory and CSV files ignore it.

- Only the parts before the first one that `may_fail` are copied. In `WHERE 1 / a.n > 0 AND a.day = 5` the
  division has to see every row, so a scan may not skip any. Here an expression can have 10,000 nodes instead of 100.
- For `a.day = 5 AND 1 / a.n > 0` the scan gets `a.day = 5`. Skipping can hide an error in rows where `a.day` is null.
  Without skipping they reach the division, because a null does not decide an `AND`.

## Removing columns

`prune_columns` goes down the whole plan once to collect which columns are used, then builds the plan again
without the others:

- A `Scan` lists only the columns that are read. `count(*)` needs none.
- A `Project`, `Values` or `Aggregate` loses the results nobody uses. An error in one of those does not
  appear any more. An `Aggregate` keeps all its groups, because they decide which rows there are.
- A `Window` loses the calls nobody uses, and goes away without any.
- `Intersect` and `Except` need every column of their inputs, because they compare whole rows. So does
  `Recursive`: its `LastRound` nodes return all columns, and with `distinct` it compares whole rows.
- `Join`, `Sort`, `Window` and `Union` hold or combine whole rows. If a node below one returns a column that only its own
  condition needed, a `Project` drops it first.

Any node except an `Aggregate` can end up without columns, for example below `count(*)`. Its rows still count,
because a [batch](columnar.md) knows its number of rows. An `Aggregate` without groups always returns one row,
so it keeps one aggregate even if nobody uses it: a plan cannot have an `Aggregate` with nothing to compute.

## Estimating rows

`estimate(plan, statistics)` returns how many rows each node of a plan returns. `Statistics` holds what the caller
knows about the tables, under the `source` of their scans. `plasma.formats.parquet.table_statistics` makes
that for a [Parquet file](../formats/parquet.md#table-statistics). [Ordering joins](#ordering-joins) uses them. They may
only decide between plans that return the same rows, because they can be far off.

A `RowEstimate` says what its number is worth:

| Text | `exact` | `at_most` | Meaning |
|---|---|---|---|
| `1000 rows` | yes | no | Counted, for example by the file |
| `about 250 rows` | no | no | Computed from statistics |
| `at most 1000 rows` | yes | yes | A limit. Nothing is known about some condition, so it counts as keeping every row |
| `at most about 250 rows` | no | yes | Both: an estimate for the conditions that are known, and nothing for others |

If a table has no statistics there is no estimate at all, except below a `LIMIT` or for an aggregate without
groups. There are no default guesses, such as a third of the rows for every condition. Code that has to
compare plans anyway must choose what an unknown means.

| Condition or node | Estimate |
|---|---|
| `x < 5`, `BETWEEN` | the part of the range between the lowest and highest value, as if values are spread evenly. Two conditions on one column narrow its range together. Not for text |
| `x = 5`, `IN` | one part per different value, as if all are equally common. Nothing for a number outside the range |
| `x IS NULL` | the counted nulls. All other conditions leave those out |
| `AND`, `OR` | the parts as if they are independent |
| `LIKE`, functions, `x < y`, `NOT (...)`, a boolean column | unknown |
| `Join` on `a.x = b.y` | all pairs, divided by the larger number of different values. The value with fewer is taken to be in the other table too |
| `Join` on several columns | the same for each, but no more combinations than the smaller table has rows if each side comes from one table. A key of two columns needs this |
| `Join` of kind `Semi` | the different values on the right, divided by those on the left. With more than one condition only a limit |
| `Join` of kind `Anti` | only a limit |
| `Join` of kind `Single` | the rows of the left input |
| `Intersect` | only a limit: the input with fewer rows |
| `Except` | only a limit: the first input |
| `Window` | the rows of its input |
| `Aggregate` | the product of the different values of its groups, at most its input. Unknown for a group that is an expression |

A column keeps its number of different values when another column is filtered, because the rows that are left
are still spread over as many values. For a column of whole numbers or dates the size of its range is the
largest number of different values there can be, and the estimate if nothing better is known. That is far too many for a column with few
values that are far apart.

The largest errors come from columns that are not independent, and from values that are much more common than others.
Results of expressions, aggregates, window functions, `Union`, `Intersect` and `Except` have no column estimates. The rows of a `Recursive` are unknown.

### Samples

A guess about a filter can be several times off, and so can a join above it, so `order_joins` may put the larger
side in a hash table. Before the optimizer runs with statistics, `sampled_statistics` in `plasma.exec.operators`
runs the rules once without them and finds each `Filter` right above a `Scan`. It reads up to 100,000 rows of the
table: the middle row group of a Parquet file, or the first rows of a table in memory. It evaluates the condition
on them and records the share of rows that pass with `Statistics.add_sample`. The estimate of that `Filter` then
uses that share instead of the guess. When the sample holds the whole table, the estimate is exact. The rows of
the columns keep what the condition says about them.

Joins, aggregates and filters elsewhere still use the guesses, so a sample only helps the joins above a filtered
scan. A CSV table is not sampled, and neither is a condition that fails on the sample. A sample of a sorted column
can be far off, because the middle row group holds only a part of its values. Choosing the side of each hash table
while the query runs, from the first rows of both inputs, would also cover joins of joins; the pipelines are fixed
before the query starts, so this does not.

## Answering aggregates from statistics

`answer_from_statistics` is a `Rule.stats`. It replaces an `Aggregate` without groups over a bare `Scan` — or
over a `Filter` above one — with a `Values` of one row, when every aggregate call can be answered from what the
source's own storage says: `min` and `max` from the exact bounds of the column, `count(*)` from the number of
rows, and `count(x)` from that minus the counted nulls. No page of the file is read.

Only statistics that a source marked as exact are used (`TableStatistics.exact`), which in practice means the
footer of a Parquet file that was read for this query, so the answer cannot rest on stale numbers. A bound is
only used when the file says it is the value itself (`is_min_value_exact` / `is_max_value_exact`), which for
text means the flag is set, because a string bound may otherwise be cut short. A float column with NaN gives
no bound.

A `Filter` above the scan is answered too, when the statistics can say what it keeps: a comparison against the
column's bounds that is true for every row or for none, `IS NULL` / `IS NOT NULL` against the counted nulls,
and `AND`, `OR`, `NOT` of those. If the filter keeps every row the aggregate is answered as without it; if it
keeps none, the aggregate is over no rows: `count` is 0 and `min` and `max` are null. Anything else leaves the
plan alone.

## Grouping the values of DISTINCT aggregates

`group_distinct_values` changes `SELECT k, sum(DISTINCT x) FROM t GROUP BY k` into
`SELECT k, sum(x) FROM (SELECT k, x FROM t GROUP BY k, x) GROUP BY k`. A `DISTINCT` aggregate keeps its values in one
table for each worker. Grouping splits that work over the cores and can spill, so it is faster and needs less memory.

All aggregates of the node have to use the same `x`, without `FILTER`. Next to them, only aggregates that don't care
about repeated values may use `x` without `DISTINCT`, such as `min`. `string_agg` stays, because it puts its values in
order.

## Self-joins with an inequality

`self_join_inequality` is a `Rule.whole`. It rewrites `SELECT DISTINCT k FROM t x JOIN t y ON x.k = y.k AND x.v != y.v`
into the groups of `t` by `k` that have `min(v) != max(v)`, projected back to `k`. The join pairs every row of a key
with every other row of that key, which is quadratic in the rows of a key; the grouping reads each row once. On a key
with many rows this is the difference between materializing millions of pairs and one pass.

The rewrite is only sound when nothing above the join counts the pairs: a `DISTINCT` or a grouping without aggregates
above it reads the keys as a set, and so does the right input of a semi or anti join, but a plain select list or a
`count(*)` does not. The rule walks down from the root carrying that, and a node that groups alone shields what is
below it, because its output holds one row per group whatever its input held.

The condition must be equalities that pair a column of one side with the same column of the other, plus exactly one
`!=` on a shared column that is not a key, and the two inputs must be the same subtree (column references compare by
position and names without their qualifier, so the aliases of `FROM t x JOIN t y` do not part them). A null key matches
nothing, so the groups whose key is null are kept out, and min and max leave nulls out, so a group whose values are all
equal or all null drops out. Keys whose grouping may not agree with equality, and compared columns without exact
extremes — floats, intervals, and booleans for `min` and `max` — are left alone, as is anything else in the condition.

## Ordering joins

`order_joins` chooses the order of inner joins and which side of a join gets the hash table. It is not a `Rule`,
because it searches whole join trees rather than changing one node. `optimize_with` runs it after the rules, and
then the rules again, because the new joins return columns that nothing uses. The first round of rules leaves out
`push_semi_joins`, so semi joins stay above the inner joins they filter and those are ordered first. When the second
round of rules changes what `order_joins` sees, it runs once more.

Inner joins directly above each other are taken apart into their inputs and the parts of their conditions.
Projections of plain columns between them do not matter. Each part goes to the lowest join that has all its
columns. A `Project` on top returns the columns in the order they were written. The rows are the same, but they
can come in another order.

### What does not move

- **Joins with a condition that may raise an error**, because it would see other pairs of rows.
- **Outer, semi and anti joins**, and any other kind. They are inputs of the joins around them, and joins below them
  are ordered on their own. A full join may swap its sides. Left and right joins keep the optional side in memory
  whichever way they are written, so a swap gains nothing. A semi or anti join whose left side is at least 4 times
  smaller becomes a `RightSemi` or `RightAnti` join with the sides swapped, so the small side gets the hash table
  and the large side streams past it. Only when an equality links the two sides, because those kinds need a key.
  The margin is wide because estimates of joins and groups are often several times off.
- **`Intersect` and `Except`**, which are inputs in the same way. The joins below each side are ordered on their own.
- **Joins with an input of which nothing is known.** Without statistics for every table, all orders are guesses, so
  the order stays as written.

The new order must also be at least 1% cheaper by the estimates, so an ordered plan does not change again.

### Cost

The cost of a join is the rows of its left side, twice the rows of its right side, which gets the hash table, and
the rows it returns. A join without an equality adds half of all pairs. The cost of a plan is the sum. These
weights are choices, not measurements.

An order needs a number even where `estimate` only knows a limit. So here only:

- An input that returns `at most` some number of rows counts as half of that. This puts `p_name LIKE '%green%'`
  ahead of the same table without a filter, but behind a filter known to keep less.
- An equality of which nothing is known finds one match for each row of the larger side, as if the
  smaller one has a key. Any other unknown condition keeps half.

### Search

Up to 12 inputs that conditions link together, every order is considered: the cheapest plan of each set of inputs is
built from the cheapest plans of its parts. With more, the two inputs whose join returns the fewest rows are joined first,
and so on. Inputs that no condition links are joined last, the smallest first, so a join without
a condition is only used if there is no other way.

The time to search if every input is linked to every other one, which is the worst case (`blood bench`, 4 cores of a
2.3 GHz Xeon that other work shared):

| Inputs | Every order | Greedy |
|---|---|---|
| 8 | 0.01 ms | |
| 10 | 0.2 ms | |
| 12 | 1.2 ms | 0.02 ms |
| 14 | 6.5 ms | |
| 100, with few links | | 0.1 ms |

### Limits

- `a.x = b.x AND b.x = c.x` does not link `a` and `c`.
- Orders with a join without a condition are not considered if there is another way, also not between two tiny tables.
- Inner joins do not move past an outer, semi or anti join.

### Later joins filter earlier ones

In `lineitem JOIN supplier ON .. JOIN (nation WHERE n_name = ..) ON s_nationkey = n_nationkey`, written in that
order, the hash table of the first join holds every supplier, though the nation leaves out most of them. Once
the order is chosen, `optimize_with` runs `filter_earlier_joins` and then the rules again. It follows the key of
each inner or semi join, whose condition is one equality of plain columns of the same type, down its left input:
through filters, sorts, plain columns of projections, group keys, the left side of left, semi and anti joins, and
either side of inner joins. Where the key comes from the right input of an earlier inner join, that input becomes a
semi join with the later join's right input, if:

- the later join's right input is filters and projections over one table, and keeps at most 80% of its rows by the
  estimate;
- the input it filters has at least 8 times as many rows as that whole table, so the lookup is worth it.

A filter that nothing is known about counts as keeping half, as in the [cost](#cost) of an order. The later join
still runs, and the rows the semi join leaves out would be gone after it, so the result is the same. The rules
that run afterwards move the semi join further down and give its table only the key column. A key that comes from
the left input of the earliest join needs nothing: the [scan under a hash join](hash-joins.md#a-built-table-saves-reading)
already skip the keys its table lacks. The rule leaves an input alone that a semi join with the same table and at
least the same filters already reads, so a plan optimized twice stays the same.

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
