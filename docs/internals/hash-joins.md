# Hash joins

An equi-join builds a hash table on one side and probes it with the other. This page maps where each
step lives. [Execution](execution.md#joins) defines the join kinds and their semantics,
[compute kernels](kernels.md#hash-join) describes the hash table itself, and
[spilling a hash join](execution.md#spilling-a-hash-join) the out-of-core path.

## From a condition to keys

`split_condition` (`pkg/exec/operators/join.blood`) splits the `ON` condition into `left` and `right`
keys — the conjuncts that are an equality or `IS NOT DISTINCT FROM` using only one side — and a
`leftover` that runs on each candidate pair inside the join, because an outer join still returns a
row whose pairs all fail it. With `=` a row with a null key matches nothing; with
`IS NOT DISTINCT FROM` (`nulls_equal`) nulls match each other. A join without any key, such as a cross
join, becomes a nested loop instead: a `KeepRows` sink holds one side and the `NestedLoop` operator
(`nested_loop.blood`) compares each row of the other side with all of it, at most `morsel_rows` pairs
at a time.

## Build and probe

- The `HashTable` sink (`Sink::HashTable`, run in `join_sink.blood`) collects the build side's
  batches in unit order. A second scheduler run evaluates the join keys and files each row by hash
  partition in its worker's `JoinBuilder`, numbering the build rows by their position; a third run
  builds partition `p` on worker `p` with `JoinTable.build` (`pkg/core/kernels/join.blood`), so each
  build row is hashed once and inserted once. A hash table holds at most 2^32 rows.
- The `HashProbe` operator (`Operator::HashProbe`) evaluates its keys on each unit and looks them up
  in all partitions, which every worker reads without locks. It gathers the matching pairs with
  `take`, left columns first, runs the `leftover` on the pairs, and returns them per kind — inner,
  left, right, full, semi, anti and their right mirrors
  ([running pipelines](execution.md#running-pipelines)). A full join also marks the build rows that
  matched, and an `Unmatched` source then returns the rest.
- `probe` hashes a block of 256 keys and works out their partitions before it looks any of them
  up. One or two integer or date keys that never match null use an integer table
  (`join_ints.blood`), and a single string key a table of its raw bytes; neither side encodes those
  keys ([kernels](kernels.md#hash-join)).

## Spilling

Under a memory limit the `HashTable` sink becomes a `Partition` sink: workers reserve what they
collect and pause when they can't, then `spill_partitioned` (`join_spill.blood`) files every collected
row into 16 spill files by `spill_partitions` of its key — the same encoded key bytes as the hash
table, mixed with the level, so equal keys on both sides land in the same partition — and keeps them
as runs. If what the sink holds plus the table's cost would take more than half of the limit, the rest
is filed at the end too. `run_probes` then runs the probe pipeline one partition at a time, building
each partition's hash table on the smaller side — `swap_sides` swaps the sides when the build side
turned out larger, turning the join kind into its mirror — and splits a partition into 16 again at the
next level, up to 4 levels. Details and the skip rules for empty partitions:
[spilling a hash join](execution.md#spilling-a-hash-join).

## A built table saves reading

A hash table that is not empty passes the range of its keys to the scan of the probe pipeline:
`scan_filter` (`key_range.blood`) adds `key BETWEEN smallest AND largest` to the scan's filter
for each probe key that is a column of the scan, and the Parquet reader then skips the row groups
outside the range ([running pipelines](execution.md#running-pipelines);
[filters as Parquet conditions](execution.md#filters-as-parquet-conditions)). For integer and date
keys it also passes a `KeyFilter` (a bitset or a Bloom filter of the keys), which `scan_condition`
turns into a `Member` condition: the reader decodes the key column first, drops the rows the filter
rejects, and decodes the other columns only for the rest.

## Tests

`join_tests.blood` and `join_ints_tests.blood` in `pkg/core/kernels`; `join_sink_tests.blood` and
`memory_limit_tests.blood` (spilling) in `pkg/exec/operators`; join semantics end to end in
`tests/sqllogictest`.
