# Execution

A [logical plan](logical-plan.md) becomes a physical plan: pipelines of operators. The physical planner and
the morsel scheduler exist, but nothing connects them yet: there is no operator that processes
rows and no driver that runs a pipeline.

## Physical plan

`plan_pipelines(plan)` (`pkg/exec/operators`) returns a `PhysicalPlan`. Each `Pipeline` has a source, a list of
operators and a sink, and rows go through it without waiting for the rest. A sink that needs all rows
before another pipeline can go on is a breaker: a hash table, kept rows, an aggregate, a sort, a window, a round of a
recursion or the rows of a [shared part](#shared-parts).

| Logical node | Physical plan |
|---|---|
| `Scan`, `Values` | a source. A scan without columns still returns every row, for example for `count(*)` |
| `Filter`, `Project`, `Limit` | an operator |
| `Aggregate` | an `Aggregate` sink, and an `Aggregated` source in the next pipeline |
| `Sort` | a `Sort` sink, and a `Sorted` source in the next pipeline |
| `Window` | a `Window` sink, and a `Windowed` source in the next pipeline |
| `Union` | a pipeline per input, which pass their rows to one with a `Union` source |
| `Intersect`, `Except` | an `Aggregate` over both inputs that counts each row, and a `Copies` operator |
| `Recursive` | a pipeline with a `Round` sink per input, and a `Recursion` source in the next pipeline |
| `LastRound` | a source |
| `Join` | a `HashTable` sink for one side and a `HashProbe` operator for the other, or without an equality `KeepRows` and `NestedLoop` |

- **Limit.** The operator stops its pipeline once it has enough rows. That includes the inputs of a union
  that feeds it.
- **Top-N.** A sort below a limit, with at most projections between them, gets `first`: the limit's
  count plus its offset. The sort only has to return that many rows. The `Limit` stays, because it
  skips the offset. Without a count, or if the sum does not fit in 64 bits, everything is sorted.
- **Order.** A pipeline with a `Sorted` source must keep the order of its rows up to its limit or the result.
- **Copies.** `Intersect` and `Except` group both inputs together by all their columns and count how often each
  row is in the left and in the right one. `Copies` reads the two counts and returns the row as often as the
  result has it, in batches of `morsel_rows`. Of rows that are equal but look different, such as `0.0` and
  `-0.0`, it returns copies of one.
- **Aggregates.** Null keys form one group. Without groups the result is exactly one row, also for empty
  input.

### Joins

An equality or `IS NOT DISTINCT FROM` between the two sides, joined to the rest of the condition by `AND`,
becomes a key. Its operands may be expressions, but one must use only left columns and the other
only right columns. With `=` a row with a null key matches nothing; with `IS NOT DISTINCT FROM` nulls match
each other (`nulls_equal`).

Where the join code lives — key splitting, the build and probe runs, spilling: [hash joins](hash-joins.md).

The other parts of the condition become `leftover`. It decides whether a pair of rows with equal keys
matches, so it must run inside the join: an outer join still returns a row whose pairs all fail it.

| Kind | In the hash table | Looked up in it | Returned |
|---|---|---|---|
| `Inner` | right | left | matching pairs |
| `Left` | right | left | pairs, and left rows without a match |
| `Right` | left | right | pairs, and right rows without a match |
| `Full` | right | left | pairs, and rows of both sides without a match |
| `Semi` | right | left | left rows with a match, once |
| `Anti` | right | left | left rows without a match |
| `RightSemi` | right | left | right rows with a match, once |
| `RightAnti` | right | left | right rows without a match |
| `Single` | right | left | as `Left`, but a second match for a left row is an error |

The physical planner does not look at the size of the tables; the optimizer has already chosen which side is
which from estimates and [samples](optimizer.md#samples). Left columns always come before right columns.
Unless you set a memory limit, an inner join can still swap its sides at runtime from a sample of the probe side
([hash joins](hash-joins.md#build-and-probe)). When a join runs with both sides filed by partition (see [spilling](#spilling-a-hash-join)), it compares their
row counts first and, if the build side turned out larger than the probe side, swaps the two before any hash
table is built: the probe side is hashed instead, and `Inner`, `Semi`, `Anti`, `RightSemi` and `RightAnti`
turn into themselves or their mirror kinds, which read the kept side from the hash table. Outer joins keep
their sides, because their unmatched rows decide which one has to be in the table.
A full join needs a pipeline of its own for the right rows without a match (`Unmatched`). It runs after
the lookups, and a union combines the two. `RightSemi` and `RightAnti` return nothing from the lookups, only
from that pipeline: the build rows that matched, or those that did not. A join of these kinds needs a key.

A join without any key, such as a cross join or `ON a.x < b.x`, compares every pair of rows. A `KeepRows`
sink holds the side that would be in the hash table, and a `NestedLoop` operator compares each row of the
other side with all of it. The parts at the start of the condition that do not read the kept side become
`row_condition`, which is computed once per row. If it is not true, the row is compared with nothing, so
`ON FALSE` costs no comparisons. Later parts stay in `condition`, because an earlier part can guard them against
an error.

### Recursion

`first` returns the rows that a recursive query starts with. Then the pipelines in `again` run in rounds, and the last
one of them is `rounds`. Its `Round` sink keeps the rows. They are what the `LastRound` sources return in
the next round. After a round without new rows the pipeline with the `Recursion` source returns all rows.

- **What runs again.** `again` leaves out hash tables and kept rows that are the same in every round, and what only
  they need. A table of which a full join marks the matched rows is always built again. An inner join
  whose right input reads the last round and whose left input does not swaps them, so that a table is only
  read and hashed once.
- **Repeated rows.** With `distinct`, a table of all rows so far finds those that are new. One thread does this, in
  the order of the rows.
- **Limit.** A limit above the recursion, with at most projections between them, sets `limit`. No other round
  starts once there are that many rows. A filter or a sort in between needs all rows.
- **No end.** A recursion stops with an error after 1,000,000 rounds.
- **Memory.** The rounds of a recursion count against `memory_limit`: the rows of all rounds, the table of
  rows so far, and what the pipelines of a round read and collect. The latter is given back
  after the round. A query with no limit set still gets 1 GiB for its rounds, so that a recursion that doubles
  its rows each round does not fill the memory.

Rounds are often tiny. Batches of fewer than 1,024 rows are put together before they are kept.

### Shared parts

A plan holds its steps, not their rows, so a part that a query reads twice, such as Q15's `revenue` view in the
join and in the subquery for its maximum, or a common table expression used twice, is in the plan twice. Once the
optimizer has moved the filters and removed the columns, the physical planner compares every part of the plan with
the others. Where one comes up more often than the node above it, a pipeline with a `Share` sink keeps its rows the
first time, and each place that has the part reads them from a `Shared` source instead. The last reader takes the
rows, the others a copy. Only parts that are worth keeping are shared:

- a part with a join, aggregate, sort, window, union, `INTERSECT` or `EXCEPT` in it;
- a filtered scan, with projections and limits, if statistics estimate its rows times its columns at 4 million
  values or fewer. A larger one is read again, as holding it could take more memory than the rest of the query.

A plain scan is read again. Nothing within a recursion is shared, because its rounds read their inputs again, and
neither is a part that holds a recursion. `EXPLAIN` shows `Keep rows for later pipelines` and
`Rows kept by pipeline N`.

### Run order

`pipelines` is in an order in which they can run one by one; the last one returns the result.
`depends_on` lists the pipelines that must have finished first. The inputs of a union push rows through
the operators above it while they run. So an input must also wait for everything the union's pipeline
depends on, and if that pipeline feeds another union, for what that one depends on. The order
of the list takes care of this.

### Text

`PhysicalPlan.outline(levels)` prints the pipelines, counted from 1, as flat blocks, which the
operator tests use. `EXPLAIN` renders the plan as a tree instead: `tree(plan, levels, statistics)`
in `pkg/exec/explain/tree.blood` prints one subtree per pipeline, rooted at its sink and ending at
its source, and the pipeline line carries the estimated rows of its input and the morsels they are
cut into, when statistics know them:

```text
Pipeline 1
  Hash table on b.k [breaker]
    Scan b (k, v)

Pipeline 2, after 1
  Aggregate count(*) AS count by a.k [breaker]
    Hash join left with pipeline 1 on a.k, if a.v < b.v
      Scan a (k, v)

Pipeline 3, after 2
  Result
    Groups from pipeline 2
```

## Morsel scheduler

`pkg/exec/scheduler` runs work on many cores with one code path for 1 to N workers. The scheduler
and the operator files it runs are mapped in [the morsel executor](morsels.md); the budget it reserves
from is in [memory and spilling](memory.md).

`run(job, settings, rows)` splits `rows` into morsels of `settings.morsel_rows` rows (100,000 by
default). It starts `settings.workers` workers on `std.tasks`. `0`, the default, means one worker
per core; the count never exceeds the number of morsels. `PLASMA_MAX_THREADS` caps it,
explicit worker counts included, and an invalid value makes `run` fail with `SettingsError`.
`settings.memory_limit` is the byte budget of a query; `memory_limit(settings)` lets
`PLASMA_MEMORY_LIMIT` override it, and when neither is set the budget defaults to 80% of the machine's memory
(`plasma.memory.total_memory`), 0 — no limit — where that is unknown. `execute` makes one `plasma.memory.Manager` for the query and reserves the
size of every batch that a sink collects or sorts and of every batch of an eagerly decoded Parquet file. Nothing
is released before the query ends, except between the rounds of a [recursion](#recursion).
`Manager.peak` keeps the most bytes reserved at one time; the memory-limit tests check that sorts,
aggregates and joins that spill keep it within the limit on one and many workers.
Each worker takes the next morsel from a shared atomic cursor, so fast workers simply take more
morsels and no worker idles while work is left.

`fit_morsel_rows(morsel_rows, rows, workers)` cuts an input into a whole number of morsels per worker,
at least four each (`MIN_MORSELS_PER_WORKER`), and each as large as it can be without going above
`morsel_rows`: 6,000,000 rows on 10 workers are 60 morsels of 100,000, and 1,500,000 rows are 40 of
37,500. With four or more per worker, fast cores take more morsels than slow ones, such as the
efficiency cores of a laptop, and the workers still finish together. Morsels never shrink below
`MIN_MORSEL_ROWS` (8,192). With one worker the size stays `morsel_rows`. Scans cut their
tables with this size.

Each `run` is one fork/join on the `std.tasks` pool. The pool's threads live as long as the process, so
a run does not start threads; it hands them its morsel loop and waits for them at the end. Keeping a
worker group for the whole query, with phases handed to it through an atomic counter, would need the
workers to call a job whose type the group does not know, and Blood has neither `dyn` nor closures that
can be stored with their captures (anomalyco/blood#12685). Measured on 10 cores, such a group saved
about 6 µs per phase when phases follow each other directly and nothing when the query does serial
work between them, because its waiting workers then slow the thread doing that work. The time
workers spend parked between phases is serial work in the driver, which only shrinking that work
removes; waking them sooner is anomalyco/blood#12295. What that work is, what runs on the workers
instead, and what is left on the driver is listed under [work between the phases](#work-between-the-phases).

A job implements `MorselWork<S>`. `start` builds one state per worker, and `step` processes one
morsel into that state. `run` returns the states, and the caller merges them: partial sums, hash
tables or result batches. Workers share the job read-only and never lock. Each `Morsel` carries its
index, so a caller that needs input order can sort the results by it. That is how one worker and N
workers give the same result.

`step` returns `Flow.Stop` to end the run early, for example when `LIMIT` is reached or a value
fails. Other workers finish the morsel they hold and take no more. Cancelling the enclosing task
scope stops the run the same way.

### Work between the phases

The work the driver does between two parallel runs is itself split over the workers, by partition or
by batch, so that no step of it grows with the input on one thread:

- **Hash table of a join.** The build side's keys are evaluated per batch, dealt to the shards and
  each shard built on its own worker (three runs in `build_join_with_types`), and the build side's
  batches are concatenated with one worker per column.
- **Group table of an aggregate.** `merge_workers` merges one hash partition per morsel on a worker
  (`MergeJob`), and the least and greatest key of every worker's table, which `borders` needs, are
  worked out on all cores as well. An aggregate with few groups (at most 8192, or 64 per worker) is
  still combined on one thread, because starting workers for that costs more than it saves.
- **Sort.** Without `first`, every run is cut into four key ranges per worker, each range is merged
  and gathered on its own worker (`merge_ranges`), and the runs' batches are concatenated with one
  worker per column. With `first`, each unit has already kept only its top rows, so the merge stops
  after `first` rows.
- **Marks of a full or right semi join.** Each worker marks the build rows it matched; the marks of
  all workers are OR-ed by row range on all cores (`merge_worker_marks`).
- **Spilling a sort.** Each worker's pieces are merged on a worker of their own (`spill_sorted`), and
  only the writes to the one run per worker stay on the driver, in the order of the workers.
- **Rounds that read from disk.** The bytes of the next CSV units (`load_chunks`) and the next batches
  of spilled runs (`fill_batches`) are read as one task per unit or batch.
- **The result as one batch.** `execute_into_batch` concatenates the result batches with one worker
  per column.

What stays on the driver between phases, and why:

- Writing to the spill files that all workers share, in unit order: the partition files of a spilled
  join (`spill_partitioned`), the one run of a spooled union or result (`spill_spooled`), and the
  partition files of a scattered aggregate (`spill_chunks`). A file is appended by one thread, and
  the order of the rows decides the result.
- Merging the sorted runs of a spilled sort between rounds (`merge_window_of`), and merging runs into
  longer ones before that (`fit_runs`): each merge holds a batch of every run, so it runs on the driver
  once per round.
- The per-worker loops after a run — error checks, counters, and putting the collected pieces back in
  unit order — which grow with the number of workers and pieces, not with the rows.
- The links that `finish_apart` merges before writing the groups of a sorted input: one per shared
  border key, not per row.

### Running pipelines

`execute(plan, tables, settings)` runs a `PhysicalPlan` over `Tables` and returns the
result batches. A table is either in-memory batches (`Tables.add`) or a file (`Tables.add_file`),
or many Parquet files as one table (`Tables.add_parquet_files`, or `Tables.add_parquet_glob` for a
glob such as `data/hits_*.parquet`). `file_table` builds the catalog entry of a file from its schema,
and `file_table_files` of many files, which must all have the same columns. A CSV file is
[parsed per scan](#scans-of-csv-files), and so is a Parquet file ([per scan](#scans-of-parquet-files)).
A Delta table is registered by the C API (`plasma.capi`): it opens the snapshot, prunes its files with the
filters the optimized plan hands the scan, reads the files that are left one per morsel on all workers, and
registers their rows with `Tables.add`, so the scan itself runs like any in-memory table. What the read
skipped is in its `DeltaScanReport`.

`execute` runs the pipelines in list order. For each one it cuts the source into units of at most
`settings.morsel_rows` rows, and the scheduler hands one unit to a worker at a time. The worker pushes
the unit through the pipeline's operators:

- **Scan** reads the planned columns of a registered table and casts each one to the type the plan
  gives it, so text is `Utf8View` from here on. A scan unit is a range of rows of one table batch.
  The worker that gets it copies and casts just that range, so reading a table uses every core and
  each row is copied once. String columns become views as the range is copied, with no second pass. A batch that a Parquet or CSV
  reader has just decoded is not copied: its arrays of the planned type move into the unit, and only the others
  are cast. A pipeline with a nested loop reads its units first, also on all workers,
  because the loop cuts them again by the number of pairs.
- **Values** evaluates each row into a one-row batch. **Union** passes on the batches of its inputs.
- **Filter** evaluates its condition and keeps the rows where it is true; null drops the row.
- **Project** evaluates each expression into a new column. A column that passes through unchanged moves out of the input batch instead of being copied; a column used twice is copied once.

A batch without columns still has a row count, so `SELECT 1` and `count(*)` need no dummy column.

The results are put back in unit order, so the rows come out in input order with any number of
workers.

A `Limit` splits the pipeline into phases. The operators before it run on all workers. Each unit
stops after `offset + count` rows, and an atomic counter stops the run once enough rows have come
through. The scheduler hands out units in order and every unit it hands out finishes, so the units
that ran are always the first ones. Applying the offset and count to their rows in order therefore
gives exactly the rows one worker would return, and later units are never read. The operators after
the `Limit` then run as the next phase.

An **Aggregate** sink takes over in the pipeline's last phase. Each worker folds its units into its
own `GroupTable` and accumulators instead of collecting batches. A second scheduler run then merges
hash partition `p` of every worker's state on worker `p` and emits the partition's groups, so the
merge also uses all cores. Without `GROUP BY` there is one group and exactly one result row, also
when there was no input. The `Aggregated` source of the next pipeline reads those batches, so
`HAVING` is a filter there. `FILTER` turns the argument into null for the rows it leaves out. An aggregate with
`DISTINCT` keeps the values of `count(DISTINCT ...)`, and computes its result from them at the end.

(spilling-a-grouped-aggregate)=
#### Spilling a grouped aggregate

Under a memory limit each worker reserves what its `GroupTable` and accumulators grow by, counted by what their
vectors allocated (`byte_size`), not by their lengths. It reserves before they grow: `GroupTable.growth` and
`Accumulator.growth` give the most they allocate for a number of new groups, which the worker expects at twice the
rate it has seen so far, plus 256. A vector that grows, and the slot array the table doubles, count whole, since
each is allocated before the old one is freed. The keys a batch encodes (`batch_bytes`) are not counted, as
scattering the batch encodes them too, like the batch itself.
Once the batch is in, the worker frees what they did not use. A hot table that flushes reserves its partial
states before it gives back the table's bytes; when they don't fit, the table stays and the worker scatters
from then on. An opt-in hot table (`hot_limit` on the worker, off by default) instead evicts only the coldest
groups once the table holds twice the limit: `GroupTable.evict` tombstones their slots in constant time each,
the next inserts reuse the tombstones, and no other group moves or rehashes, so the frequent keys keep their
groups and accumulators between batches. The evicted keys' hashes go to a frequency sketch that grows the
limit when repeatedly evicted keys dominate the evictions. Evicted ids stay allocated, so accumulators
indexed by group id keep their layout; once the allocated ids outnumber the live groups four times over, the
worker flushes all live groups and starts a fresh table. When the table can't grow, the worker stops adding
groups before the batch and scatters rows instead: it encodes their keys into `KeyRows` and files them with their aggregate inputs by
hash partition, eight partitions per worker. Those chunks are reserved too.
When a chunk can't be, the worker finishes its morsel, marks itself paused and returns `Stop`, which ends the
scheduler round once the other workers finish their morsels. Every morsel below the highest one any worker ran
is done, so `run_units` spills on the driver thread and starts another round at the next morsel:
`spill_chunks` turns each worker's chunks into batches (encoded keys as `LargeBinary`, their hashes, then the
inputs) and appends them to one `SpillFile` per partition, and frees their reservations. Workers of the new
round start with empty tables.

Before the merge, a spilled aggregate writes the workers' tables to disk too, unless it has a
`COUNT(DISTINCT)`, another aggregate with `DISTINCT`, or a `MEDIAN`, whose states are a set of values and a list of values per group, so
those plans scatter their rows instead. `spill_tables` writes, for every worker and partition, one
batch of the groups' encoded keys and their partial states from `Accumulator.state`: counts, sums, minimums
and maximums, the 128-bit parts of a decimal sum, or the sum and sum of squares of a variance (128-bit
for integers and decimals, float for floats) and the five sums of a `CORR`. The states the worker flushed go to the same runs. It keeps each batch as a run and frees the tables, so the
merge has the memory they held. A round reads the runs of its partitions back and merges them with
`Accumulator.merge_state`; split partitions split those runs by key hash like their spilled rows.

`merge_workers` then merges the partitions a round at a time, from the last down, at most as many as there
are workers and as fit in half the free memory, counting four times the bytes of a spill file and its
partial states for the file read back, its batches, their chunks and the table they merge into. It reads back their spill files, which removes
them, and each worker merges one partition from every worker's table or spilled partial states, in-memory
chunks and spilled chunks.
Only one round of spilled rows is in memory at once.
As each round ends the merged groups are reserved while half the limit stays free, which leaves the merge
room, and once a batch does not fit `write_spool` writes the rest of them to a run per round. When the merge is
done it frees what the workers' tables reserved, and the merged output's own reservation is released too: the
driver accounts the output batches through `done.held`, so holding both the merge's reservation and the
driver's accounting would count the same bytes twice against the limit and spill the output of an aggregate
that fits. The runs go to `spools` of the pipeline whose source is
`Aggregated`, which then reads its input through `spooled_input`: the groups still in memory are written to a
run too, and the runs feed the pipeline like a [spilled union](#spilling-a-union).

The number of partitions is fixed when workers start to scatter, so with many groups one partition can be too
large on its own. `merge_oversized` then writes that partition's in-memory chunks to its file and keeps it as a
run, and `merge_split` splits the run's rows into 16 runs by `subpartition_of` their key hash at the next level,
reading as many batches as fit in an eighth of the free memory at a time, as it concatenates them and copies
them per sub-partition, so that each sub-partition gets one batch from them. `GroupTable.split_groups` splits the partition's groups in every worker's table the same way, and
each sub-partition is merged on the driver thread, or split again while it does not fit, for up to three
levels like a [spilled join](#spilling-a-hash-join).
`run_phase` removes any spill file still left when the phase fails. `Executed.spilled` counts the bytes
written.

To see what each worker holds on many cores, `worker_counts` counts per worker what its scan phase left in
it, with or without a memory limit: the rows it aggregated, the groups in its table and in its flushed
partial states, the rows and bytes of the chunks it scattered, the bytes of its table's keys, of its
accumulators and of its row ids, and what it reserved from the memory manager (`AggWorkerCounts`). What a
limit does not count on every core is the difference between what a worker holds and what it reserved —
the table's batch buffers, the row ids of its last morsel and growth the reservation did not foresee.
`plasma.exec.explain.aggregate_workers` renders the counts as the EXPLAIN ANALYZE metrics of the aggregate,
one line per worker plus a total, with the uncounted bytes last; the golden files in
`tests/golden/explain_analyze` are the reviewed output.

A **Sort** sink sorts each unit into a `SortedRun` on the worker that ran it; with `first` (top-N)
each unit keeps only its top rows with `top_n_run`. After the run, the units' rows are concatenated
with one worker per column. With more than one worker and no `first`, `split_runs` cuts every run into
four key ranges per worker, and each worker merges whole ranges with `merge_run_range` and gathers
them, one batch of `morsel_rows` rows each; the output is the ranges in key order. Otherwise
`merge_runs` merges the runs in unit order on one worker, and the workers gather the rows in sorted
order. Equal keys keep their input order with any number
of workers, unless the sort spills. The `Sorted` source passes those batches on in order, so a `LIMIT` above it
takes the first rows.

A top-N sort whose first key is an integer, decimal, date, time or timestamp also keeps a **bound** (`TopKey`,
`top_bound.blood`). Once a batch has `first` rows, the worst of them on the first key bounds the result: any row
whose first key comes after it has `first` better rows and can never be returned. Rows that tie with the bound stay,
because later keys may still put them first. Keys are placed as `u64` ranks, smaller first, and the workers share the
best bound in one atomic minimum. Each batch drops the rows after the bound before it is sorted. When the first
key is a column of a streamed Parquet scan, through filters and projections of columns, each row group is read
with an extra condition, `column <= bound` (`>=` for `DESC`, or a null with `NULLS FIRST`), so row groups whose
statistics can't beat the bound are skipped and counted in `row_groups_skipped_by_statistics`. A decimal wider than
`i64` counts as its smallest or largest value, and those values never become a bound.

(spilling-a-sort)=
#### Spilling a sort

Each worker reserves the batches it sorts. With `first`, every 16 pieces of a unit are cut back to the unit's
first rows, and the memory of the rows dropped is freed. When a batch can't be reserved, the worker keeps the
batch, marks itself paused and stops like a [grouped aggregate](#spilling-a-grouped-aggregate). `spill_sorted`
then merges each worker's pieces with `merge_sorted` on a worker of its own, and writes them, in batches of
`morsel_rows` rows, to a `SpillFile` per worker that `keep` turns into a `SpillRun`, and frees the worker's
reservations. If the sort has spilled
when its last round ends, the rest of the pieces become runs too, and the pipeline's output is a `SortMerge`
in `Progress.merges` instead of batches. Its file paths go to `Progress.run_paths`, and the query removes
those files when it ends or fails, or when `Running.close` closes it.

The pipeline that reads the `Sorted` source gets a `Merge` input. `SortMerge` holds one batch of each run
and its `SortedRun`. `merge_window` finds how far every run can be merged: up to the smallest last key among
the runs with batches left on disk, so no row is merged before one still on disk. `merge_between` merges those
rows, and they are gathered into batches of exactly `morsel_rows` rows, so the number of units is known up
front. A run whose held rows are all merged reads its next batch. The run with the smallest last key always
runs out, so every window merges at least one batch. `run_units` makes the units of a round ready on the
driver thread before the workers run them, and the round ends once the merge and a copy of its units would
hold more than half of the free memory. When the last pipeline streams its result, the rounds run as the
result is read, and their batches are freed after each round.

The merge holds a batch of every run, so before it starts `fit_runs` merges runs into longer ones until a
batch of each takes at most a quarter of the free memory. It counts every run as if its batches were as big
as those of the run with the biggest ones, since the runs it writes have bigger batches than the many small
runs of a top-N sort.

A **Window** sink collects its rows and [computes the calls](#window-functions). A window with partition keys
that does not evaluate whole partitions hash-partitions its rows on the partition keys only, instead of sorting
them globally; the others sort by the partition and order keys. The `Windowed` source passes the result on.

(spilling-a-window)=
#### Spilling a window

A window that hash-partitions files its rows by bucket, one run per bucket, when they do not fit in memory,
into as many buckets as a quarter of the budget allows files of at least 1 MiB, at least 16. Each bucket is then
read back, sorted by the partition and order keys and [evaluated](#window-functions) on its own, in batches of
buckets that together fit half the memory budget, the largest first. A bucket that needs too
much memory is split again with new hashes, at most three times into at most 64 parts at once, and kept whole
when all its rows land in one part again, as with a single key. The evaluated rows are written to new runs in
bucket order, which the `Windowed` source reads. A bucket that still does not fit fails with an error.

A window that sorts globally spills [like a sort](#spilling-a-sort). `window_merged` then reads the merge one
batch at a time and reserves three times each batch's size: the rows, the columns `window_rows` evaluates from
them and the window columns. When a reservation fails, `window_whole` computes the window over every partition
it holds that is whole, that is all but the last one, whose rows may go on in the next batch. It writes the rows
with their window columns to a new run and keeps only the last partition. After the last batch it computes the
rest. The `Windowed` source then reads that one run through a merge of its own, like the `Sorted` source of a
spilled sort. A partition that doesn't fit on its own fails with an error.

(spilling-a-union)=
#### Spilling a union

Under a memory limit the inputs of a union have a `Spool` sink instead of collecting their rows: workers reserve
the batches they collect, and one that can't pauses like a [grouped aggregate](#spilling-a-grouped-aggregate).
`spill_spooled` then writes the batches of all workers to one run, in unit order, with the columns as nullable as in the union's
input, and `Progress.spools` keeps the runs for the union pipeline. When that pipeline runs, `spooled_input`
writes the rows that the other inputs hold to runs as well and frees them, and the pipeline reads all the runs
as a `Runs` input, a round of batches at a time. A union that is the last pipeline streams its result from the
runs the same way.

(spooling-the-result)=
#### Spooling the result

When the last pipeline doesn't stream its result, `start_query` runs it whole. Under a memory limit its
`Result` sink becomes a `Spool` sink like that of a [union input](#spilling-a-union), and if it spills,
`Progress.result_runs` keeps its runs. The result is then a tail with a `Result` input that reads those runs
a round of batches at a time as the result is read, without running any operators again.

`run_pipeline` runs the operators below a `Limit` as a phase of their own that collects the rows the limit
needs. Under a memory limit that phase has a `Spool` sink too, with every column nullable, which stops at the
rows needed like a `Collect` sink. If it spills, `limited_runs` reads the runs back in unit order and writes
only the rows the limit keeps to new runs, holding at most a quarter of the free memory at once, and the
operators above the limit read those as a `Runs` input.

A **HashTable** sink collects the build side's batches in unit order. Three more scheduler runs build the
`JoinIndex`: each worker evaluates the join keys of some batches into its own `JoinBuilder`, numbering the rows by
their position in the build side; `JoinLayout.of` picks how keys find their place from the ranges of all builders;
each worker deals its keys to the shards of that layout; and each shard is built on one worker
([kernels](kernels.md#hash-join)). The batches are then concatenated with one worker per column, so a build row
number is a row of one batch. A hash table holds at most 2^32 rows.

A **HashProbe** operator evaluates its keys on each unit and seeks them in the index, which every worker reads
without locks. It gathers the matching pairs with `take`, left columns first. When the condition has a `leftover`,
it runs on those pairs, and only pairs where it is true match:

- `Inner` returns the matching pairs.
- `Left` and `Right` return each probe row's pairs, or the row once with nulls for the other side
  when none match. The output keeps probe row order within a unit.
- `Single` does what `Left` does, and fails when a row has a second match.
- `Semi` returns each probe row with a match once, `Anti` each row without one.
- `Full` does what `Left` does, and each worker also marks the build rows that matched. After the
  probe pipeline, the marks of all workers are combined on all cores, split by row range. The
  `Unmatched` source then returns the build rows nobody marked, after nulls for the left columns.
- `RightSemi` and `RightAnti` only mark the build rows. Their `Unmatched` source returns the marked rows
  (`matched: true`) or the rows nobody marked, without padding.

A key with `nulls_equal` (`IS NOT DISTINCT FROM`) matches null to null; with `=` a row with a null
key matches nothing.

When the hash table is empty, a probe of kind `Inner`, `Semi`, `RightSemi` or `RightAnti` returns no rows.
A pipeline that scans a table and has such a probe then reads none of its input, so a filter that leaves
the build side empty also saves reading the probe side. `Anti` returns each unit as it is, without
evaluating its keys.

A hash table that is not empty passes the range of its keys to the scan of the probe pipeline. `scan_filter` adds
`key BETWEEN smallest AND largest` to the scan's filter for each key of a probe of kind `Inner`, `Semi`, `RightSemi`
or `RightAnti` that is a column of the scan, through filters, projections and earlier probes that leave every row
in, and that does not match nulls. The Parquet reader then skips the row groups outside the range, so a filter on
the build side also saves reading the probe side. Only integer, date and decimal keys of the same type on both sides
count, and only hash tables that are in memory; a probe after one that marks build rows or fails on a second match
gets no range, because the rows it would leave out still count there.

For the same keys of an integer or date type, the scan also gets a filter of the keys themselves. Before the scan of
such a pipeline starts, `prepare_key_filters` makes a `KeyFilter` of each key column of the hash table, once per
table and on all workers, from the index itself: a bitset over the range when the keys are dense enough, a
split-block Bloom filter for a single hashed key otherwise, and only the range for several keys
([kernels](kernels.md#hash-join)). A bitset whose keys fill more than half of their range is dropped, as it would
keep most of the rows that the range keeps. `scan_filter` hands the others to the scan. The scan keeps one copy of
them in its `ParquetPlan`, `scan_condition` adds `Member { column, filter }` to the Parquet condition with the
position of the filter, and every reader of the scan borrows the filters through `Reader.with_key_filters`. A
streamed scan works out its `ScanFilter` once, while it decides whether to stream. The condition skips no row group
or page, but with `filter_rows` the reader decodes the key column first and drops the rows the filter rejects, so
the other columns of the probe side are decoded only for rows that can match. The reader stops filtering a row
group once its filters keep more than half of the rows. A filter never rejects a key of the table, so the probe
still gives the same rows.

(spilling-a-hash-join)=
#### Spilling a hash join

Under a memory limit a **HashTable** sink is a `Partition` sink: workers reserve the batches they collect, and
one that can't pauses like a [grouped aggregate](#spilling-a-grouped-aggregate). `spill_partitioned` then files
every collected row by `spill_partitions` of its key into 16 spill files, one per partition, and keeps them as
runs. If the sink spilled, or what it holds plus `table_bytes` of its rows (the keys twice and 144 bytes per row, as
measured) would take more than half of the limit, the rest is filed at the end too, and `Progress.spilled` holds a `SpilledBuild`
instead of a hash table; run `k` belongs to partition `k % 16`. `spill_partitions` hashes the same encoded key
bytes as the hash table, so equal keys on both sides land in the same partition, and mixes in the level, so
the partitions don't follow the hash table's own.

`run_probes` splits a pipeline at each `HashProbe` whose build side spilled. The operators before it run with a
`Partition` sink that files every row by the probe keys, cast to the build key types. The rest of the pipeline
then gets a `Partitions` input, and `run_partitions` runs it one partition at a time. Before the first partition,
`swap_sides` counts the rows of both sides' runs and, when the build side has more of them, swaps the sides:
`keys` become the probe keys (still encoded as the build key types, so equal keys still share a partition and
compare the same), each partition's `build` runs become its `probe` runs and back, and the `HashProbe` turns
into its mirror kind with the build side's keys. The hash table of each partition is then built on the smaller
side. `run_partitions` reads the partition's build rows, holds them, builds the hash table with
`build_join_with_types` and puts it where the probe looks for it, then runs the partition's probe rows from
their runs, a round of batches at a time like any other source. A
partition whose build files take more than half of the free memory is split into 16 again first, at the next
level, up to 4 levels. Each partition's files are removed as soon as it is done. Before the next partition,
what the sink collected is spilled if less than half of the memory is free. Several spilled joins in one
pipeline chain: the operators from one spilled probe up to the next file their rows for the next one.

A partition without probe rows is skipped unless the join is `Full`, and so is one without build rows for
`Inner`, `Semi`, `RightSemi` and `RightAnti`. For `Full` and `RightAnti`, `send_unmatched` sends the partition's build rows that no probe row matched
through the operators after the probe once its probe rows are done, the way a nested loop does, and
`Progress.unmatched_sent` tells the join's `Unmatched` pipeline that it has nothing left to send. A last
pipeline with a spilled probe runs whole instead of as its result is read.

A **KeepRows** sink puts its rows side by side in one batch, at most 2^32 rows.

A **NestedLoop** operator makes at most `morsel_rows` pairs at a time and evaluates the condition on them. Each
batch of results goes through the operators above it into the sink before the next pairs are made. The pairs
of a unit are therefore never in memory together, also with several nested loops above each other.

- Units are cut to about 1,048,576 pairs each, but into no more than about 4,096 units on top of those the
  source gave. That gives all workers something to do when a few rows meet many, and it limits how long
  a `LIMIT`, an error or a cancelled scope waits for the other workers.
- A unit stops as soon as it has the rows that a `LIMIT` needs. A row of a semi or anti join stops at the
  end of the pairs that hold its first match.
- For `Full`, the kept rows without a match go through the operators above once all units are done. They
  need no pipeline of their own.

What the pairs become can still be large: a result, a full sort, a hash table and the inputs of a union
are held in memory. A sort with `first` keeps at most about twice that many rows per unit.

### Results taken one batch at a time

`start_query(plan, tables, settings)` runs every pipeline but the last and returns a `Running` query.
`Running.next` returns the next result batch. When the last pipeline streams, it runs only as batches are
taken: its sink is the result, and it has no `Limit` and no nested loop. Each `next` runs one round of
about four units per worker, hands out the batches of that round in unit order and frees what the round held,
so the result never has to fit in memory at once. Rows come out in the same order as with `execute`.

Any other last pipeline runs whole in `start_query`, and `next` hands out its batches. The hash tables of
the joins a streaming pipeline probes stay in memory until the query is dropped. A result without rows
gives one batch without rows. The C API keeps the `Running` query behind a result handle (see
[results that stay in the engine](interop.md#results-that-stay-in-the-engine)).

A round that scans a file takes fewer units when their arrays would need more than half of the free memory.

`sink_csv` and `sink_parquet` (`write_files.blood`) write a `Running` query to a file:

- The file has the same bytes as `write_csv` or `write_parquet` gives for the whole result.
- `CREATE TABLE AS` and `COPY TO` use them. `INSERT` into a file passes the scan of the old rows as `old`, whose rows
  are written first.
- The CSV sink holds four batches per worker, or a quarter of a memory limit that was set. The Parquet sink holds rows until every worker has a column to
  encode, or until they take `row_group_bytes`. The memory manager does not count what the sinks hold.
- The rows go to a temporary file next to the target, which is renamed at the end. A query can therefore write
  to a file it reads, and a query that fails leaves the old file as it was. A pipe or device is written directly.

### Window functions

`window_rows` computes the calls of one `Window` node in these steps. Each runs on all workers, also if there is
only one partition:

1. Sort the rows by the partition keys and the order. A window with partition keys that does not evaluate
   whole partitions instead hash-partitions the rows on the partition keys only, sorts each bucket by the
   partition and order keys on its own in batches that fit the memory budget, and maps the results back to the
   input rows with a row id column, so its output keeps the input order. Without keys the rows stay as they are.
2. Evaluate the arguments of the calls, one batch at a time, and put them side by side.
3. Find the rows where a partition or a group of ties starts.
4. Build a tree of totals for each aggregate that needs one, or `RowRanks` for a quantile.
5. Compute the results for `morsel_rows` rows at a time.

If every call is an aggregate over its whole partition, as in `sum(x) OVER (PARTITION BY k)`, the rows don't need an
order. `whole_partitions` finds such a node. Its `Sort` sink keeps the rows as they come and only sorts them if they
are spilled. `grouped_results` then finds the partitions with a `GroupTable` for each batch, merges those, and gives
each row the result of its partition.

A moving aggregate is not computed again for every row, because that takes rows times frame length:

- If the frame starts at the start of the partition, each total is the previous one plus the new rows.
- Frames in `ROWS` of up to 64 rows are added up row by row.
- Other frames use the tree. Its lowest level has a total for each 16 rows, the next for each 256, and so on. A frame
  adds the largest nodes that lie inside it and the single rows at its ends, so the work grows with the logarithm of its length.
- `EXCLUDE` cuts a frame into at most three parts, which are added up as one.
- `string_agg` joins the texts of every frame anew. Each result has a copy of them anyway.

Quantiles have no totals. [`RowRanks`](kernels.md#quantiles-of-a-range) sorts each partition once and then finds the
value of a frame in a few steps, however long the frame is. Only frames and partitions of up to 64 rows go row by row.

A sum of `bigint` or `ubigint` is computed as a decimal and converted at the end, because the total of a node can be out of
range where the result is not. Sums of floats can differ in their last digits when the frame is long, because the
additions happen in another order than in PostgreSQL.

Each bucket is evaluated in memory, at most 2^32 rows, and so is a window without partition keys, whose rows
are all in memory at once.

### Scans of Parquet files

`Tables.add_file` reads the footer of a Parquet file and its tail, from the page indexes and Bloom filters written
after the data to the end, and keeps only those in memory. It decodes no data. Each scan in a query reads its row
groups from disk again, decodes its own columns, and hands the reader its filter as a condition. A query that scans
a file twice reads it twice. A scan without columns, as in `count(*)`, takes the number of rows from the footer.
An aggregate without groups over such a scan goes further: the [optimizer](../internals/optimizer.md#answering-aggregates-from-statistics)
answers `min`, `max` and `count` from the footer's row-group statistics and reads no page at all. The
reader packages behind these scans are mapped in [format readers](format-readers.md).

`Tables.add_parquet_files` opens many files the same way and lays them out in one address space: file `i` starts at
`base[i]`, with a gap wider than the 1 MiB that merges byte ranges between files, and the offsets of its row groups
move by its base (`FileMetadata.rebased`). The table's one `metadata` then holds the row groups of all files, and
scans, statistics and readers work on it as if the files were one: a streamed scan takes any file's row groups as its
units and reads their bytes from the file that owns them at the offset minus its base, and the footers of all files
together answer the row count and the bounds of a column. The files must have the same columns; registering refuses a
file that differs.

A file with at least two row groups per worker streams, and under a memory limit so does any file with more than
one row group: a unit of the scan's pipeline is one row group, and the
worker that takes it reads it from disk, decodes it and pushes its batches through the pipeline before it takes
the next. Of each row group it reads only the chunks of the scan's columns, one read per run of chunks less than
1 MiB apart, and nothing of a row group that the statistics rule out for the scan's condition
([`needed_ranges`](../formats/parquet.md#parts-of-a-file)); the reader skips that row group by the same check, so the
counts do not change. A trait method can't read files, so the driver runs these units in a loop of its own
(`run_round`) rather than through `plasma.exec.scheduler.run_on`, with the same shared counter. All row groups
are one round, which ends early only when an aggregate or sort stops to spill; the workers keep their state, so
it goes on where it was. One row group per worker is in memory at a time, and counts against `memory_limit`; a
`LIMIT` stops reading once it has its rows.

When two row groups per worker fit in what is left of the memory limit, each worker reads ahead
(`run_groups_ahead`): it takes the next row group as it starts on the one it has, and a task of its own reads it
from disk while the worker decodes, so a worker does not wait for the disk between row groups. Both count against
`memory_limit`; when they don't fit, workers read one row group at a time as above. A worker keeps the buffers of
the row group it decoded (`spare`) and reads the next one into them with `std.sys.Fs.read_at`; the read-ahead task
gets them through a channel of one slot. Two sets of buffers per worker take turns, so a warm scan allocates no
read buffers. A row group taken ahead still
runs when the round stops, except on a worker that stopped because it had no room: that worker keeps it
(`pending`) and runs it first when the round goes on.

Without a memory limit, a file with fewer row groups, or a scan below a nested loop join, is read whole and decoded with
[`read_row_groups`](../formats/parquet.md#on-all-cores) before its pipeline starts, so that every worker still gets
morsels. Its bytes are dropped after decoding. With fewer than two row groups per worker, a task of that read is one
column of a row group rather than the whole row group, so a file with one large row group still decodes on as many
workers as it has columns. Each task opens its own `Reader` for one column; the readers keep the same rows of the row
group, as they check the same condition, so their batches line up and are put back together column by column. Nested
columns are not split, because the reader skips pages only in flat ones and their readers could keep different rows;
nor are columns that share a name, which a reader of one column cannot pick out.

When there are still more workers than such column tasks, a column chunk of a row group with more than 2^20 rows
is split into ranges of about 2^20 rows (`split_rows`), and a task reads one range with `ReadOptions.group_rows`.
With an offset index each range starts at a page of its column, so no page is decoded twice and the pages before
the range are not read; without one, a range starts at a multiple of `batch_rows`, and its reader walks the page
headers before it and decodes the page it starts in. Each reader keeps the rows of the whole row group that the
condition and the page index keep, then only those in its range, and cuts its batches where a reader of the whole
row group would, starting from the rows kept before the range. So the pieces of all ranges line up with the
batches of one reader: `join_ranges` concatenates the two pieces of the batch in which a range starts and passes
the others on unchanged. A page is counted by the reader of the range in which it starts, and a reader whose range
the condition rules out still counts the pages of its range as skipped, so the summed counts match one reader's.
`ReadOptions.row_range` with `ColumnChunk.row_ranges` offers the same ranges planned at multiples of `batch_rows`
instead, so that pieces cut the same batches without any copying.

The Parquet reader itself reuses its read buffers across row groups: when a row group ends, the reader returns the
decompression buffers of its column cursors (the decompressed page, the decoded values and the unpacked definition
levels) to a pool keyed by buffer size, and the next row group takes the smallest buffer that fits from that pool instead
of allocating a new one. A warm reader therefore allocates no new read buffers per row group, which keeps `madvise`
and page faults out of the read loop.

`execute_with_counts` also returns a `ScanCounts` for each scan of a Parquet file: the position of its pipeline in
the plan, how many row groups and pages were read and skipped, and how many values were decoded.

### Scans of CSV files

`Tables.add_file` infers the schema of a CSV file from its first rows and cuts the file into chunks of about
1 MiB that end where a row ends ([`FileLayout`](../formats/csv.md#reading-in-chunks)). Only the chunk bounds stay in
memory, and the rows they count are the table's statistics. A scan streams like one of Parquet row groups: a
unit joins up to eight chunks, so that each worker gets at least two units, and before each round the bytes
of the next units are read from disk on all cores, one task per unit. The workers parse them with
`Reader.chunk` and push the batches
through the pipeline. A round reads no more than half the memory that `memory_limit` leaves free, but at least
one unit. The CSV reader itself is mapped in [format readers](format-readers.md).

The arrays a worker decodes from a unit are not reserved, so under a limit `run_units` runs fewer workers: as
many as twice the largest unit's decoded size fits in half the free memory, and at least one. For a Parquet
row group `decoded_bytes` counts its rows times each column's width, or for a column without a fixed width its
bytes in the file and a view per row; for CSV the unit's bytes. Under a limit, a unit takes at most an eighth of it: `csv_source` cuts a larger one again where rows
end with `FileLayout.split`, which reads it a piece of that size at a time. A scan below a nested loop join parses the whole file on all workers before its pipeline starts.

### Filters as Parquet conditions

`condition_for` turns the filter of a scan into a [condition](../formats/parquet.md#skipping-data) for the Parquet
reader. Every row for which the filter is true meets the condition; others may meet it too.
Filters above the scan still run, so the result does not depend on what is skipped.

Scans read with [`filter_rows`](../formats/parquet.md#filtering-rows), so the reader also drops the rows that fail
the parts of the condition on one column. It decodes those columns first and the scan's other columns only for the
rows they keep, which saves most of the decoding of a selective filter. When they keep more than half of a row
group's rows, it decodes the rest of that row group whole.

It translates comparisons of a column with a literal, `BETWEEN`, `IN`, `IS NULL`, `IS DISTINCT FROM`, boolean
columns, and `AND`, `OR` and `NOT` of those. A part it cannot translate is left out of an `AND`, but makes a
whole `OR` impossible to translate.

- A cast around the column is ignored if it keeps every value: integers to integers or decimals, decimals to the same
  or a larger scale, `real` to `double precision`, times to a finer unit. Other casts can round, so `CAST(big AS
  double precision) = 0.5` is not translated.
- A column is only used if the file stores it in the type the table gives it.
- A column that shares its name with another column of the file is not used.

### Expressions

`evaluate(expr, batch)` turns the expression into a list of instructions and runs each of them on the
whole batch. Each instruction has a selection, the rows it may look at. `AND`, `OR`, `CASE`, `COALESCE`,
`IN` and `BETWEEN` narrow that selection for the arguments they guard:

- The right side of `AND` runs for the rows where the left side is not false, and that of `OR` where the
  left side is not true. `WHERE k <> 0 AND 10 / k > 1` therefore never divides by zero.
- A `CASE` result runs for the rows that reach it, and a `COALESCE` argument for the rows where all earlier
  ones are null.
- The tested value of `IN`, `BETWEEN` and `CASE x WHEN` is computed once.

If a guarded argument cannot raise an error, it runs for all rows, because that is faster.

`execute` checks every expression of the plan before it reads any data. An expression without a kernel
gives an error even if no row would reach it. Among those that do not run yet:

- casts from `time` and `interval`
- casts between a `timestamp` and a time zone other than UTC, and from `timestamp with time zone` to `text`
- a `time` plus or minus anything, and an `interval` times or divided by a number
- `LIKE` with an escape character that is not constant

A `Limit` does not guard the expressions before it. They run for a whole unit, so a row after the last one
the query returns can still raise an error.

### Pipeline breakers

Aggregates and sorts collect all their input before they emit anything, so each worker keeps its
own state while the morsels stream through, and the states are merged at the end:

- **Hash aggregate.** Each worker builds its own `GroupTable` and accumulators without locks. The
  merge is split into as many hash partitions as there are workers. First each worker's table lists
  its groups by partition with `GroupTable.partition_groups`, one table per morsel. Worker `p` then
  merges the groups listed for partition `p` of every table with `GroupTable.merge_groups` and
  `Accumulator.merge_groups`, so the merge runs on all cores, no group is merged twice, and no worker
  walks the other partitions' groups. With one worker table there is nothing to merge, and its groups
  are the result. The output is the partitions one after another.

  A worker's table is hot: it holds at most 65536 groups, and at most two morsels' worth of rows, so it
  stays in the cache while rows of frequent keys find their group in it. When a batch leaves it with more,
  `flush_hot` moves all its groups to the worker's `flushed` list as partial states (`Accumulator.state`)
  by hash partition and starts an empty table. The merge of partition `p` merges those states with
  `Accumulator.merge_state`. So no worker's table grows to millions of groups and rehashes, and the merge
  inserts each flushed group once per flush instead of once per worker table. A worker that runs alone,
  and an aggregate with a `COUNT(DISTINCT)`, whose state is a set of values, never flush.

  Pre-aggregating pays off only when it shrinks the input. With many distinct keys, every worker's
  table ends up with nearly all of them, and the merge inserts them all again. So after two morsels'
  worth of rows, a worker that holds or has flushed more than half as many groups as rows it has seen stops
  adding groups. From then on it scatters each batch's encoded keys and argument values into the hash
  partitions (`GroupTable.scatter`), and the merge of partition `p` aggregates the rows scattered to
  `p` (`GroupTable.insert_rows`, `Accumulator.update`). Most keys are then inserted once. A worker
  that runs alone never scatters. Scattered rows stay in memory until the merge.
- **Hash join build.** Each worker collects the keys of some of the build side's batches in its own
  `JoinBuilder`, then deals them to the shards of the layout that all builders' key ranges chose. Worker
  `p` builds shard `p` of the `JoinIndex`, the only place each build row is put. The key filters for
  the probe side's scan are filled from the index on all workers too.
  Probing is a streaming step: every worker seeks its morsels in all shards, read-only.
- **Sort.** Workers sort each morsel into a `SortedRun`. The runs are cut into key ranges, and
  each worker merges whole ranges of all runs, ordered by morsel index. Equal keys are never split
  between ranges, so they keep their input order, as with one worker. `ORDER BY ... LIMIT` keeps
  only the top rows of each run with `top_n_run` and merges them on one worker.

These kernels are described on the [kernels page](kernels.md). The hash table of a join is mapped in
[hash joins](hash-joins.md), the group table and accumulators in [grouped aggregation](group-by.md).
Tests run them on real worker
threads and check that the result matches one worker.

Blood benchmarks can't use threads yet (anomalyco/blood#9150), so scaling is measured end to end by
`bench/scaling`, which times SQL workloads on one worker and on all cores; see `bench/README.md`.

## Metrics

Every run counts the rows and the time of each step of each pipeline (`pkg/exec/operators/metrics.blood`). This is always
on. EXPLAIN ANALYZE shows the counts.

To read them while a query runs, make them first and pass them in:

```text
let metrics = Metrics.new(plan)
// another task may call metrics.snapshot() at any time
execute_with_metrics(plan, tables, settings, metrics)?
```

`execute_with_counts` returns the last snapshot in `Executed.metrics`, and `Running.metrics` gives one for a result
that is taken batch by batch.

**Counting.** A worker counts in its own `Laps` and adds them to the shared counters when a unit ends. Each step of a
unit ends with `lap`, which reads the clock once and adds the time since the last lap to that step. So the laps of a
worker add up to all its time, and no step is counted twice. A new kind of operator only has to call `lap` with its
slot and the rows it returned.

**Steps.** The source is node 0, the operators follow in plan order, and the sink is the last node. A pipeline can run as
several phases, because of a `LIMIT` or a join that spilled. `Meter` says at which node a phase starts:

| Work | Counted at |
|---|---|
| Collecting the rows for a `LIMIT` | the `LIMIT` |
| Filing the probe rows of a spilled join by partition, and reading them back | the join. The rows count once |
| The unmatched rows of a full join | the join |
| Work after the last unit, such as merging groups or building a hash table | `finish_ns` of the pipeline |

**Memory.** `memory_bytes` is the `recent_peak` of the query's memory manager, restarted when a pipeline starts. It includes
what earlier pipelines still hold.

**Progress.** With a handle in `Settings.progress`, a worker also writes the rows of its pipeline to that handle when a unit
ends (`pkg/exec/operators/progress.blood`). Only one thread can hold a handle at a time. A worker that finds it taken
goes on, because the next unit writes newer numbers.

**Cost.** TPC-H at scale factor 1 took 2199.0 ms with the counting and 2197.5 ms without it: the sum of the median times of
the 22 queries over 10 alternating rounds of 5 runs, on a 4-core Linux machine. Single queries differed by up to 7% in either
direction, which is the noise of that machine.
