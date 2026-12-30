# Memory

Plasma keeps only the data a query needs in memory. Registering a Parquet file reads only its footer. A
query on a file with many row groups reads a few row groups at a time from disk, two for each core
(fewer when a limit leaves no room for them); under a limit you set it does so for every file with more than one
row group. Of those row groups it reads only the columns it uses, and skips the ones its filter can't match. It
filters and projects them, and drops them before it reads the next. A `LIMIT` stops reading once it has its rows.
Under a limit you set, fewer cores decode at once when the arrays decoded from a row group would not fit for all
of them, so a small limit makes a scan slower rather than larger.

A CSV file is read the same way: registering it reads its first rows for the schema and finds where its rows
end, and a query parses a few chunks of about 1 MiB at a time on all cores. Under a limit smaller than
eight chunks, the chunks are cut smaller so that they fit. Rows that break the CSV rules fail the query that
reads them.

What a query must keep, it counts against a memory limit: the groups and rows of a `GROUP BY`, the rows it
sorts, the rows a join builds its table from, the rows it returns and the rows a `LIMIT` keeps, the row groups and CSV chunks it has read from disk, and the
columns of a small Parquet file that it decodes whole. By default the limit is 80% of the machine's memory: on
Linux the smaller of its physical RAM and the cgroup memory limit the process runs under; where the platform does
not report its memory (macOS today) there is no default. Unless a limit is set, the rounds of a
[recursive query](../sql/common-table-expressions.md#recursive-queries) are capped at 1 GiB on top of it.

To set one, set `PLASMA_MEMORY_LIMIT` before starting Python:

```sh
export PLASMA_MEMORY_LIMIT=8GB
```

The value is a whole number of bytes, optionally followed by a unit: `B`, `KB`, `MB`, `GB` or `TB`
(powers of 1024; `KiB`, `MiB`, `GiB` and `TiB` mean the same). Unset or empty means the default of 80% of
memory. Any other value is an error when a query starts, with a message that says what to set.

A `GROUP BY` that needs more than the limit spills to disk: it writes the rows it has not aggregated yet to
temporary files, along with the groups it has aggregated so far, and reads them back a part at a time to
finish. A part that does not fit in the limit is split into smaller parts and written again, so many groups
take more disk traffic but not more memory. Groups that do not fit once they are aggregated go to temporary
files too, for the rest of the query to read. The
files go to the system's temporary
directory (set `TMPDIR` to put them elsewhere) and are removed when the query ends, also when it fails.
The answer is the same as without a limit.

Other queries that need more than the limit stop with an error that says how much they held and needed:

```text
the query needs more memory than its limit of 8192 MiB: it holds 8190 MiB and needs 64 MiB more. Raise memory_limit or PLASMA_MEMORY_LIMIT
```

An `ORDER BY` that needs more than the limit spills too. Each core writes the rows it has sorted to a
temporary file, and the files are merged as the result is read, a batch of each at a time. With many files,
some are first merged into longer ones, so the merge fits in the limit. Plasma never holds the whole sorted
result: read it with `to_reader()` to keep it out of memory in Python as well. When a sort spills, rows with
equal sort keys can come out in any order. The merge needs room for a batch of rows from each file, so a
limit of only a few MiB can still be too small.

A join whose hash table needs more than the limit spills too. Both of its inputs are split by the join key
into 16 temporary files each, and the join runs one pair of files at a time, so only the rows of one part of
the hash table are in memory at once. A part that is still too large is split again. A hash table that, with
the rows it is built from, would take more than half of the limit is split the same way, so the rest of the
query has room. A hash table takes about 150 bytes for each row besides its keys. A
join where very many rows have the same key stops with an error, because splitting by key can't make their
part smaller.

Window functions that need more than the limit spill too: their rows are sorted on disk by the `PARTITION BY`
and `ORDER BY` keys, and the window is computed a few partitions at a time as the sorted rows are read back.
Each partition still has to fit in the limit, so a window without `PARTITION BY`, which is one partition of
every row, stops with an error when its rows do not fit.

The inputs of a `UNION ALL` write their rows to temporary files too once they don't fit, and what reads the
union reads them back a few batches at a time, also when the union is the result itself.

The rows a query returns go to temporary files too when they don't fit, and are read back a few batches at
a time as you read the result, so a query that returns the rows of a large join works under a small limit.
Read the result with `to_reader()` to keep it out of memory in Python as well. The rows a `LIMIT` keeps go
to temporary files the same way, so `ORDER BY ... LIMIT` with a large count works under a small limit too.
