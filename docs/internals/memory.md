# Memory and spilling

Every query gets a byte budget, and the operators that can hold many rows — hash join, hash
aggregate, sort, window, the inputs of a union, the result — reserve from it and spill to temporary
files when the budget runs out. [Design](design.md#streaming-and-spilling) gives the reasons;
[execution](execution.md) says what each operator spills and when; this page maps the pieces.

## The manager and the spill files

`pkg/core/memory` has two pieces:

- `Manager` (`manager.blood`) tracks one query's budget: `Manager.new(budget)` and
  `Manager.with_default_limit(total)` create one, `reserve(bytes)` returns a `Reservation` or fails
  with `OutOfMemory`, `release` gives a reservation back, `used` / `available` / `peak` report, and
  `add_spilled` / `spilled` count the bytes written to disk.
- `SpillFile` and `SpillRun` (`spill.blood`): `SpillFile.create(schema)` makes a temporary file,
  `write` appends batches to it, and `keep` turns it into a `SpillRun` that outlives the writing
  handle; `SpillRun.read(i)` reads batch `i` back and `remove` deletes the file. The compiler rejects
  code that could leave a spill file behind, and reading a `SpillFile` back removes it.

A spill file holds the Arrow buffers of each batch exactly as they are in memory — `spill_batch` and
`read_spilled` ([columnar layout](columnar.md#spilling-batches)) — so spilling needs no conversion and
the schema stays in memory. Spill files never leave the process, so they need no standard format.

## Limits and settings

- `settings.memory_limit` is the budget of a query; `memory_limit(settings)` lets
  `PLASMA_MEMORY_LIMIT` override it. When neither is set, the budget defaults to 80% of the
  machine's memory: `plasma.memory.total_memory` takes the smaller of physical RAM and the cgroup v2
  `memory.max` of the process's cgroup where the platform reports them, and no limit where it does
  not (macOS today, [anomalyco/blood#10990](https://github.com/anomalyco/blood/issues/10990)).
  The user-facing knobs are described in [the user guide](../user-guide/memory.md).
- `PLASMA_MAX_THREADS` caps the worker count independently; see [the morsel executor](morsels.md).

## The reservation protocol

- `execute` makes one `Manager` per query and reserves the size of every batch that a sink collects
  or sorts and of every batch of an eagerly decoded Parquet file. Nothing is released before the
  query ends, except between the rounds of a [recursion](execution.md#recursion). `Manager.peak`
  keeps the most bytes reserved at one time, and the memory-limit tests check that sorts, aggregates
  and joins that spill keep it within the limit on one and many workers.
- A breaker reserves what it collects. When a reservation fails, the worker finishes its morsel,
  marks itself paused and stops the round (`Flow.Stop` in the [morsel executor](morsels.md)). Blood
  traits are pure, so the workers can't write files: the driver thread spills, then resumes with the
  next morsel. What each breaker spills and how the spilled runs are merged back:
  [grouped aggregate](execution.md#spilling-a-grouped-aggregate),
  [sort](execution.md#spilling-a-sort), [window](execution.md#spilling-a-window),
  [union](execution.md#spilling-a-union), [result](execution.md#spooling-the-result),
  [hash join](execution.md#spilling-a-hash-join).
- Rows that a sink collects without reserving still count against the budget, and a query that
  goes over it fails with an error instead of spilling.
- The spill files of a query's runs are removed when the query ends or fails, or when
  `Running.close` closes it.

## Tests

Unit tests sit next to the code: `manager_tests.blood` and `spill_tests.blood` in `pkg/core/memory`,
and operator-side spilling in `pkg/exec/operators` (`memory_limit_tests.blood`, `join_spill.blood`,
`union_spill.blood`, `window_spill.blood`, `sort_sink_tests.blood`), forcing spills with a tiny budget
on one and many workers. CI also runs the whole pytest suite under `PLASMA_SPILL_STRESS=64KiB` (the
`spill-stress` hook in `.pre-commit-config.yaml`), so every query path has to work with a 64 KiB
budget.
