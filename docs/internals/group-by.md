# Grouped aggregation

`GROUP BY` builds one `GroupTable` per worker plus one set of accumulators, then merges them on all
workers. This page maps the code. [Compute kernels](kernels.md#grouping) describes the table and
[kernels](kernels.md#aggregate-functions) the accumulators;
[pipeline breakers](execution.md#pipeline-breakers) describes the parallel merge.

## The pieces

- `GroupTable` (`pkg/core/kernels/groups.blood`) maps each distinct key to a dense group id.
  `insert(keys, ids)` hashes the keys of a block of 256 rows, then finds or adds each one's group in
  an open-addressing table that doubles when half full. Keys are stored encoded — a validity byte, then
  canonical bytes: 8 for numbers, booleans and dates, 16 for decimals, a length and the bytes for
  strings — but a single fixed-width key is read straight from its column, and dictionary-coded keys
  with few combinations find their group through their codes. Keys follow SQL grouping: nulls
  form one group, `NaN` matches `NaN`, `0.0` matches `-0.0`, and `1.5` and `1.50` match only after the
  cast to one type that the planner adds. `with_ranges` packs keys that fit in 64 bits together,
  using the ranges the optimizer's statistics give for plain column keys (the physical planner passes
  them via `plan_pipelines_with`); a key outside its range uses the general encoding instead, and
  `merge` refuses tables with other ranges, because all tables of one aggregate must agree.
- Accumulators (`pkg/core/kernels/aggregate.blood`, `aggregate_state.blood`) hold one state per
  group, update it per batch and merge with `merge_groups` / `merge_state` — running totals,
  `COUNT(DISTINCT)` as a set of values, and the decimal sum of a `bigint` that can overflow a node
  but not the result.
- The `Aggregate` sink (`pkg/exec/operators/aggregate_sink.blood`): each worker builds its own
  `GroupTable` and accumulators without locks. The worker's hot table holds at most 65,536 groups and
  at most two morsels' worth of rows, so it stays in cache; `flush_hot` moves its groups out as
  partial states by hash partition when a batch leaves it with more. When a worker holds or has
  flushed more groups than half the rows it has seen — many distinct keys — it stops adding groups and
  `scatter`s each batch's encoded keys and argument values into the hash partitions instead, so most
  keys are inserted once during the merge. The merge is split into as many partitions as there are
  workers: `partition_groups` lists each table's groups by partition, and worker `p` merges the groups
  listed for partition `p` of every table (`merge_groups`, `Accumulator.merge_groups`), so the merge
  runs on all cores and no group is merged twice. With one worker there is nothing to merge. When the
  workers' tables hold at most 8,192 groups together, or 64 for each worker, and nothing was flushed,
  scattered or spilled, one thread merges them all: that is faster than splitting so few groups.
- Integers that lie close together have slots. If the only key is an integer whose range from
  statistics has more than 8,192 numbers (fewer find their group in the table's array just as fast) and
  few enough that a slot for each takes about two words for each row of a morsel, every worker's table
  is made by `GroupTable.with_slots`: it has a group for every number of the range and one for null
  from the start, at the key's distance from the least number, and notes which of them rows have. A
  row finds its group without a hash or a lookup, and since every worker gives a key the same group,
  `merge_slots` combines the tables 8,192 slots at a time on all cores, slot by slot, writing only the
  slots that some row has. A key outside the range, from statistics that are out of date, gets a group
  behind the slots, and those groups merge the usual way. Such a table is never flushed and never makes
  its worker scatter; under a memory limit, or with one worker, tables aren't made that large in advance.
- Units whose keys ascend keep their groups apart. When a worker starts a unit (a morsel or row group)
  and its table holds only groups whose keys ascended (see [compute kernels](kernels.md#grouping)), the
  table and its accumulators are set aside and the unit starts an empty one. An input sorted by its key,
  or written over time, then gives every unit keys of its own. At the merge, if every table (set aside or
  not) has one key of one word without nulls, and the ranges of their keys overlap at most where one
  table's range ends and the next one's begins, only the groups of those shared keys are combined, into
  the first table that has them; every table then writes its own groups, without the ones it gave away,
  on all cores. Nothing is hashed or partitioned. Otherwise the tables that were set aside merge by
  partition like those of the workers. Such a table is never flushed as a hot table and never makes its
  worker scatter, and under a memory limit units aren't set apart, so that the spill sees every group.
- Null keys form one group; without groups the result is exactly one row, also for empty input.
- Which expressions go into the `Aggregate` node and which are computed above it is decided by
  `plasma.plan.Grouping` (`pkg/planner/plan/grouping.blood`) during lowering
  ([lowering SQL](sql-lowering.md#grouping)).

## Spilling

Under a memory limit the `Aggregate` sink reserves the batches it collects; a worker that can't
reserve pauses and stops the round, the driver spills the workers' partial states to spill files, and
the merge reads them back partition by partition —
[spilling a grouped aggregate](execution.md#spilling-a-grouped-aggregate). The reservation protocol
is in [memory and spilling](memory.md).

## Tests

`groups_tests.blood`, `packed_keys_tests.blood` and `aggregate_tests.blood` in `pkg/core/kernels`;
`aggregate_sink_tests.blood`, `grouping_sets_tests.blood` and `memory_limit_tests.blood` (spilling) in
`pkg/exec/operators`; aggregation semantics end to end in `tests/sqllogictest`.
