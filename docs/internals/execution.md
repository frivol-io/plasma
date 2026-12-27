# Execution

## Morsel scheduler

`pkg/exec/scheduler` runs work on many cores with one code path for 1 to N workers.

`run(job, settings, rows)` splits `rows` into morsels of `settings.morsel_rows` rows (65,536 by
default). It starts `settings.workers` workers on `std.tasks`. `0`, the default, means one worker
per core; the count never exceeds the number of morsels. Each worker takes the next morsel from a
shared atomic cursor, so fast workers simply take more morsels and no worker idles while work is
left.

A job implements `MorselWork<S>`. `start` builds one state per worker, and `step` processes one
morsel into that state. `run` returns the states, and the caller merges them: partial sums, hash
tables or result batches. Workers share the job read-only and never lock. Each `Morsel` carries its
index, so a caller that needs input order can sort the results by it. That is how one worker and N
workers give the same result.

`step` returns `Flow.Stop` to end the run early, for example when `LIMIT` is reached or a value
fails. Other workers finish the morsel they hold and take no more. Cancelling the enclosing task
scope stops the run the same way.

Blood benchmarks can't use threads yet ([#201](https://github.com/frivol-io/plasma/issues/201)),
so scaling is measured end to end.
