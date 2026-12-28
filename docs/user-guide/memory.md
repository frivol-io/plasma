# Memory

Plasma keeps only the data a query needs in memory. A query on a Parquet file with many row groups
decodes a few row groups at a time on each core, filters and projects them, and drops them before it
takes the next. A `LIMIT` stops reading once it has its rows.

What a query must keep, it counts against a memory limit: the rows it sorts, the rows a join builds its
table from, the rows it returns, and the columns of a small Parquet file that it decodes whole. The
file's own bytes are not counted yet. By default there is no limit.

To set one, set `PLASMA_MEMORY_LIMIT` before starting Python:

```sh
export PLASMA_MEMORY_LIMIT=8GB
```

The value is a whole number of bytes, optionally followed by a unit: `B`, `KB`, `MB`, `GB` or `TB`
(powers of 1024; `KiB`, `MiB`, `GiB` and `TiB` mean the same). Unset or empty means no limit.
Any other value is an error when a query starts, with a message that says what to set.

A query that needs more than the limit stops with an error that says how much it held and needed:

```text
the query needs more memory than its limit of 8192 MiB: it holds 8190 MiB and needs 64 MiB more. Raise memory_limit or PLASMA_MEMORY_LIMIT
```

Sorts, joins and aggregations do not spill to disk yet, so for now the limit turns running out of memory
into a clear error instead of a crash.
