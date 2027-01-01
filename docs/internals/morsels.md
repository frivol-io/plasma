# The morsel executor

One code path runs a query on one core or on all of them. `pkg/exec/scheduler` cuts the rows of a
source into morsels; worker threads take morsels from a shared atomic cursor and push each one
through a whole pipeline, so fast workers simply take more morsels and no worker idles while work is
left. [Execution](execution.md#morsel-scheduler) tells the same story from the query's side; this page
maps the pieces and says where to change them.

## Settings and environment

`Settings` (`pkg/exec/scheduler/scheduler.blood`) carries the three knobs of a run:

- `morsel_rows` — rows per morsel, 100,000 by default. `fit_morsel_rows` cuts an input into a whole
  number of morsels per worker, at least four each so fast cores take more than slow ones, none above
  `morsel_rows` and none below `MIN_MORSEL_ROWS` (8,192);
  scans cut their tables with the fitted size, so a small table still uses every core and the workers
  finish together.
- `workers` — worker threads on `std.tasks`. `0`, the default, means one worker per core, and the
  count never exceeds the number of morsels (`worker_count`, `plan_workers`). `PLASMA_MAX_THREADS`
  caps it, explicit worker counts included; an invalid value fails `run` with `SettingsError`.
- `memory_limit` — the query's byte budget, read by `memory_limit(settings)`. `PLASMA_MEMORY_LIMIT`
  overrides it, and when neither is set the budget defaults to 80% of the machine's memory. See
  [memory and spilling](memory.md).

## The scheduler loop

`run(job, settings, rows)` — and `run_on`, which resumes with given worker states — is generic over
the work:

- Rows split into morsels with `morsel_count` and `morsel_at`. Each `Morsel` carries its index, so a
  caller that needs input order sorts the results by it; that is how one worker and N workers return
  the same rows in the same order.
- A job implements `MorselWork<S>`: `start` builds one state per worker, `step` processes one morsel
  into that state. `run` returns the states and the caller merges them — partial sums, hash tables,
  result batches. Workers share the job read-only and never lock.
- `step` returns `Flow.Stop` to end the run early, for example when `LIMIT` is reached or a value
  fails. The other workers finish the morsel they hold and take no more. Cancelling the enclosing
  task scope stops the run the same way.

## Small inputs

A short query loses its time in fixed costs, not in work, so the dispatch is shaped to keep them low:

- **One worker runs inline.** When a run fits on one worker (`plan_workers` never starts more workers
  than there are morsels), `run` and `run_on` run the loop on the calling thread: no scope, no handoff
  to a pool thread. A query with many tiny pipelines — the small tables of a join — pays that per
  pipeline, so it runs where the caller already is.
- **The cursor is padded.** Workers take morsels from one atomic counter; it sits in a
  `std.sync.CachePadded` so that workers pulling morsels do not fight over its cache line.
- **Unit sizing follows the input.** `plan_morsels(rows, morsel_rows, workers)` returns the fitted size
  and count for an input: `fit_morsel_rows` cuts a small input into a whole number of morsels per worker
  (at least `MIN_MORSELS_PER_WORKER` each) so that every worker gets work and fast cores take more, with
  no morsel above `morsel_rows` and none below `MIN_MORSEL_ROWS`. Scans cut their tables with the fitted
  size (`scan_morsel_rows`), so a small table still uses every core. A scan of Parquet row groups is the
  exception: its units are whole row groups, split further only by column and by row range when a file
  has too few row groups to keep every worker busy (`plan_tasks` in `parquet_read.blood`).
- **Freed read buffers stay for the next scan.** A scan that reads a whole file takes its buffer from the
  table's pool and gives it back after decoding, so the next scan — of the same pipeline, the next
  pipeline, or the next query on the same registered table — reuses the mapped pages instead of faulting
  new ones in. See [freed memory stays](memory.md#freed-memory-stays).

## How a query drives it

- `plan_pipelines` (`pkg/exec/operators/planner.blood`) turns a logical plan into a `PhysicalPlan`:
  pipelines of a `Source`, `Operator`s and a `Sink`, cut at the breakers (`Sink.is_breaker` in
  `pipeline.blood`). [The physical plan](execution.md#physical-plan) maps logical nodes to pieces.
- `execute` and `execute_with_counts` (`driver.blood`) run the pipelines in list order and return
  the result batches. Each pipeline's source is cut into units of at most `morsel_rows` rows, handed
  to one worker at a time, and the worker pushes its unit through the operators into the sink.
  Parquet row-group scans are the exception: a trait method can't read files, so the driver runs
  those units in a loop of its own (`run_round`) with the same shared counter
  ([scans of Parquet files](execution.md#scans-of-parquet-files)). What the driver does between the
  parallel runs of a pipeline — merging group tables, building hash tables, merging sorted runs,
  concatenating batches, spilling, reading a round's inputs — runs on the workers too, split by
  partition or batch; [work between the phases](execution.md#work-between-the-phases) lists it and
  what stays on one thread.
- `start_query` (`lazy.blood`) runs every pipeline but the last and returns a `Running` query;
  `Running.next` returns the next result batch. When the last pipeline streams, each `next` runs one
  round of about four units per worker and frees what the round held, so the result never has to fit
  in memory at once ([results taken one batch at a time](execution.md#results-taken-one-batch-at-a-time)).
- `execute` makes one `plasma.memory.Manager` for the query and reserves the size of every batch a
  sink collects or sorts. [Memory and spilling](memory.md) covers what happens when a reservation
  fails.

(the-operator-map)=
## The operator map

Every operator is a `Source`, `Operator` or `Sink` variant in `pkg/exec/operators/pipeline.blood`,
planned in `planner.blood` and run by `driver.blood`. To change what an operator does, find its row:

| Pipeline piece | Variants | Files in `pkg/exec/operators` |
|---|---|---|
| Read rows | `Source::Scan`, `Source::Values` | `scan.blood`, `file_scan.blood`, `parquet_scan.blood`, `csv_scan.blood`, `json_scan.blood`; the readers themselves in `pkg/formats/` — [format readers](format-readers.md) |
| Filter, project, limit | `Operator::Filter`, `Project`, `Limit` | `evaluate.blood`, `compile.blood` — [expressions](execution.md#expressions) |
| Hash join | `Operator::HashProbe` + `Sink::HashTable` | `join.blood`, `join_sink.blood`, `join_spill.blood`; the index in `pkg/core/kernels/join.blood`, its key filters in `join_filter.blood` — [hash joins](hash-joins.md) |
| Join without a key | `Operator::NestedLoop` + `Sink::KeepRows` | `nested_loop.blood` |
| Grouped aggregate | `Sink::Aggregate` | `aggregate_sink.blood`; `GroupTable` and accumulators in `pkg/core/kernels/groups.blood`, `aggregate.blood`, `aggregate_state.blood` — [grouped aggregation](group-by.md) |
| Sort | `Sink::Sort` | `sort_sink.blood`, `sort_merge.blood`, `top_bound.blood`; the kernel in `pkg/core/kernels/sort.blood` |
| Window functions | `Sink::Window` | `window.blood`, `window_frames.blood`, `window_aggregates.blood`, `window_spill.blood` |
| Set operations, union | `Operator::Copies`, `Source::Union` | `copies.blood`, `union_spill.blood` |
| Recursive queries | `Source::Recursion`, `Source::LastRound`, `Sink::Round` | `recursion.blood`, `recursion_plan.blood` |
| Results | `Sink::Result` | `driver.blood`, `lazy.blood` |
| Writing files | — | `write_files.blood` |
| EXPLAIN text | — | `outline.blood`, the EXPLAIN tree in `pkg/exec/explain/tree.blood`, and `pkg/exec/explain` for metrics |

Unit tests sit next to the code (`*_tests.blood`). They run the breakers on real worker threads and
check that N workers return what one worker returns ([pipeline breakers](execution.md#pipeline-breakers)).
