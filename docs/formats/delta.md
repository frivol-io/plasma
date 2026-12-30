# Delta Lake

:::{note}
Status: `pkg/formats/delta` reads tables, creates them, and appends, overwrites and changes rows (DELETE,
UPDATE and MERGE). It cannot change the schema. SQL and Python can query a table; see
[Query a table from SQL and Python](#query-a-table-from-sql-and-python).
:::

## Query a table from SQL and Python

A Delta table is a scan source for SQL and the Python API, registered by the folder of the table (the one
with the `_delta_log` folder in it):

```python
import plasma as pm

pm.sql("SELECT city, sum(qty) FROM events GROUP BY city", events="/data/events")  # a folder path
pm.sql("SELECT * FROM events", events=pm.DeltaTable("/data/events", version=3))    # an older commit
pm.sql("SELECT * FROM events", events=pm.DeltaTable("/data/events", at="2026-01-31T12:00:00Z"))
pm.scan_delta("/data/events").filter(pm.col("qty") > 2).collect()
pm.read_delta("/data/events", version=3)
```

`pm.DeltaTable(path, version=..., at=...)` names the table in a `pm.sql` call; a plain path reads the newest
version. `version` is a commit number, `at` a time (a `datetime` or an RFC 3339 string) — the newest version
committed at that time is read. `pm.scan_delta` gives a lazy frame and `pm.read_delta` reads the table right
away, also with `version` or `at`.

A scan reads the active files of the snapshot with the Parquet reader, one file per morsel on all workers.
Before that, it prunes with [the log's partition values and statistics](#skipping-files), using the filters
the plan hands the scan, so a `WHERE` on a partition column reads only the files of that partition. Deletion
vectors and column mapping of the log are applied, and the skipped files are counted in the scan's report
that EXPLAIN ANALYZE shows.

## Open a table

```text
provide { objstore.Local(objstore.LocalRoot.open("/data")?) } {
    let table = plasma.formats.delta.Snapshot.open("sales")?
    for i in 0..table.files.len() {
        let batches = table.read_file(i)?
    }
}
```

`Snapshot.open` takes the folder of the table in the [object store](storage.md); `""` is the root of the
store. The snapshot has the version, protocol, schema, partition columns, table properties and active files.
Each file has its path in the table folder, size, modification time, partition values and number of deleted
rows.

`statistics(i)` gives what the log says about `files[i]`: the number of rows, and the null count, minimum and
maximum of each column. A value that does not fit the type of its column is left out. Writers may cut long
texts and round timestamps down to milliseconds, so a `max` of these can be smaller than the largest value.
The number of rows includes the deleted ones.

## Skipping files

A read can skip the files that cannot have a matching row, from the partition values and the statistics of
the log, like other Delta readers do:

```text
let filter = plasma.formats.delta.Filter.and([
    plasma.formats.delta.Filter.compare("day", .GtEq, .Date(20_000)),
    plasma.formats.delta.Filter.compare("id", .Lt, .Integer(1_000)),
])
let pruning = table.prune(filter)?
for i in pruning.files {
    let batches = table.read_file(i)?
}
// Or read the files that are left in one go:
let batches = table.read_where(filter)?
```

A `Filter` is a predicate on the rows: `Filter.compare(column, op, value)` with one of the operators `.Eq`,
`.NotEq`, `.Lt`, `.LtEq`, `.Gt`, `.GtEq`, `Filter.is_null(column, negated)` for `IS NULL` and `IS NOT NULL`,
and `Filter.and`, `Filter.or` and `Filter.not` to combine them. `Filter.all()` is true for every row and
`Filter.none()` for none. A column is named as in the table schema; a field of a struct is `outer.inner`.
Naming a column that the table does not have is an error.

`prune(filter)` gives a `Pruning`: the indices of the files that may have a matching row, the indices of the
skipped files, and the sum of their sizes. A file is skipped only when no row of it can make the filter true:

- A partition column has one value for all rows of its file, so a comparison with it decides for the whole
  file. A null partition value makes every comparison unknown, so such a file is skipped by `=` and by
  `IS NOT NULL`, and kept by `IS NULL`.
- For another column, the minimum and maximum of the file decide: `id > 100` skips a file whose maximum is
  100 or less. The null count decides `IS NULL` and `IS NOT NULL`, and a comparison with a value that every
  row is null for. A file whose statistics are missing, or name no bound for the column, is never skipped
  because of them.
- A file whose rows are all deleted, or that the log says has no rows, is always skipped.

Values compare across the numeric types, so an integer column can be pruned with a double literal. Texts
compare byte by byte. A value that cannot be ordered, such as NaN, never prunes.

`read_where(filter)` prunes and then reads the files that are left, in file order; it does not filter the
rows themselves. Statistics that the log does not parse are treated as missing, so a damaged `stats` string
never stops a read.

## Older versions

`Snapshot.open_version(table, 5)` opens the table as it was after commit 5, with the schema, protocol and
properties of that version. Writers delete old log files after some time. If the files for a version are gone,
the error names the oldest version that can still be read.

`Snapshot.open_at(table, time)` opens the newest version that was committed at that time or before. A time
after the last commit gives the newest version. It is an error if no commit is old enough.

The time of a commit comes from the log if the table has in-commit timestamps. Otherwise it is the time at
which the store wrote the log file, so it changes if the table is copied. A commit that looks as old as the one
before it, or older, counts as one millisecond later than that one.

## How the log is read

Plasma starts at the newest complete checkpoint and applies the commits after it. For an older version, it uses
the newest checkpoint that is not newer than that version.

It reads classic checkpoints in one or more files, and v2 checkpoints in Parquet or JSON with their sidecar
files. If a part of the newest checkpoint is missing, Plasma uses an older one or the commits.

It is an error if a commit is missing, or if `_last_checkpoint` names a newer version than the log has. The
table would otherwise look older than it is. A `_last_checkpoint` that is not valid is ignored. Compacted
log files and checksum files are not used.

## Types

| Delta | Plasma |
|---|---|
| `byte`, `short`, `integer`, `long` | Int8, Int16, Int32, Int64 |
| `float`, `double`, `boolean`, `date` | Float32, Float64, Boolean, Date32 |
| `decimal(p, s)` | Decimal128 |
| `string`, `binary` | Utf8, Binary |
| `timestamp` | Timestamp in microseconds, UTC |
| `timestamp_ntz` | Timestamp in microseconds without a time zone |
| `struct`, `array`, `map` | Struct, List, Map |
| `void` | Utf8, null in every row |

Any other type is an error.

A partition value of a `timestamp` column can be written without a time zone. It is then in the time zone of
the system that wrote it, which the log does not name. Plasma takes it as UTC, so the value is off if that
system used another time zone.

## Rows

`read_file(i)` reads `files[i]` and gives batches with the columns of the table schema, in that order.

- Partition columns come from the log, also if the file has a column with that name.
- A column or struct field that the file does not have is null. This happens when a column was added later.
- A column that the table schema does not have is left out.
- A column with another type, or whose name differs only in upper and lower case, is an error.

The whole file is read into memory. It can have up to 4 GiB.

### Column mapping

A table with column mapping gives its columns fixed names or ids in the files, so that they can be renamed and
dropped without writing the files again. Plasma supports the modes `name` and `id`, also for fields inside
structs, lists and maps. Snapshots, rows and statistics have the names of the table. With `id`, it is an error
if a file has no field ids.

The mode is ignored if the protocol of the table does not have column mapping. Some versions of Spark list
the feature for writers only; Plasma then uses the mode.

### Deletion vectors

A deletion vector lists the deleted rows of a file. `read_file` leaves these rows out. The vector can be in
the log or in a file of the table folder, and can have up to 256 MiB. Plasma checks its size, its number of
rows and, for a file, its checksum. It is an error if one of them differs from the log, or if the vector
deletes a row that the data file does not have.

## Write to a table

```text
let table = plasma.formats.delta.create_table("sales", schema, plasma.formats.delta.TableOptions {
    partition_columns: ["day"],
})?
let writer = plasma.formats.delta.TableWriter.new(table, plasma.formats.delta.WriteOptions { mode: .Append })?
for batch in batches { writer.add(batch)? }
let version = writer.commit()?.version
```

`create_table` makes version 0, without rows. It is an error if the folder has a Delta table already.
`TableOptions` has the partition columns, the name, the description and the table properties. Plasma accepts
the `delta.` properties in the list below and all properties without that prefix.

`TableWriter.new` takes the newest snapshot of a table. `add` writes data files, and `commit` puts them in the
log as one version. Readers see all rows of the write or none. `.Append` adds rows; `.Overwrite` replaces all
rows of the snapshot. If a write fails or is stopped, the table does not change. Data files that no version
uses can stay in the table folder.

A batch needs the columns of the table, in the same order and with the same types. A missing or extra column,
another type, or a null in a column that cannot be null is an error. Types without a row in the table above
cannot be stored. An empty text in a partition column is an error, because Delta Lake would read it as null.

`file_bytes` sets the size at which a data file ends, 128 MiB by default. Each set of partition values has its
own files. If the open files take more than `memory_bytes`, 512 MiB by default, the largest one ends early.

## Change rows: DELETE, UPDATE and MERGE

`DmlWriter` changes the rows that are already in a table, in the way the DuckDB delta extension does: it
rewrites the files that a change touches instead of writing deletion vectors. The commit has a remove
action for every rewritten file and an add action for every new one.

```text
let table = plasma.formats.delta.Snapshot.open("sales")?
let writer = plasma.formats.delta.DmlWriter.new(table, plasma.formats.delta.WriteOptions {})?
writer.delete_where(plasma.formats.delta.Filter.compare("day", .Lt, .Date(20_000)))?
let version = writer.commit()?.version
```

- `delete_where(filter)` deletes every row for which the filter is true. Files that the filter skips by
  their partition values or statistics are not read.
- `update_where(filter, values)` replaces every selected row with a row of `values`, the first replacement
  for the first matching row in file and row order, and so on. The new rows are partitioned again, so an
  update of a partition column moves its rows to the files of the new value.
- `merge(source, matches, actions, clauses)` merges source rows into the table. `matches` and `actions` have
  one entry per row of `source`: `matches[k]` is the target row that source row k matched, a `MergeTarget`
  with the index of the file in `Snapshot.files` and the row in it, or nothing when it matched none, and
  `actions[k]` says what happens to a matched row: `.Update` replaces it with the next row of
  `clauses.update_values`, `.Delete` removes it and `.Keep` leaves it as it is. Source rows without a match
  are inserted when `clauses.insert_unmatched` is set. A source row may match at most one target row, and a
  target row at most one source row; otherwise the write fails.

One commit does one kind of change: a writer that deleted and then updated rows fails with an error. A
change that matches nothing still commits, without actions. `commit` writes the operation (`DELETE`,
`UPDATE` or `MERGE`) with the predicate or the row counts into `commitInfo`.

Tables with `delta.appendOnly` refuse every `DmlWriter`, like they refuse an overwrite.

### Several writers at once

A commit file is only created if it does not exist yet, so two writers can never make the same version. The
writer that comes second looks at the commit that won:

- An append goes after it, unless it changed the schema, the properties or the protocol of the table.
- An overwrite only goes after it if it also did not add or remove files.
- A change of rows (DELETE, UPDATE or MERGE) only goes after it if it also did not remove a file that the
  change rewrites.

Otherwise `commit` fails with an error of kind `Conflict`. Open the table again and repeat the write.

If the store fails and Plasma cannot find out whether the commit was written, the error says so. Look at the
table before you repeat such a write.

### Statistics

Plasma writes the number of rows of each data file, and the null count, minimum and maximum of its first 32
columns. A bound is always true, but not always exact:

- Texts are cut to 32 characters. A cut maximum gets a last character that is one higher.
- Timestamps have whole milliseconds, down for the minimum and up for the maximum.
- Booleans, binary values, lists and maps have only a null count. Fields of a struct count as columns.
- A column with NaN has no maximum, and an infinite bound is left out.

### Checkpoints

After every tenth version, the writer also writes a classic checkpoint and `_last_checkpoint`. If that fails,
the commit is still good, and `checkpoint_error` of its result says what went wrong. Plasma does not delete
old log files or data files.

### Properties that a write follows

| Property | Default |
|---|---|
| `delta.appendOnly` | `false`; with `true`, an overwrite and every change of rows are an error |
| `delta.checkpointInterval` | `10` |
| `delta.checkpoint.writeStatsAsJson`, `delta.checkpoint.writeStatsAsStruct` | `true`, `false` |
| `delta.dataSkippingNumIndexedCols` | `32`; `-1` is all columns |
| `delta.deletedFileRetentionDuration` | `interval 1 week`; how long checkpoints list removed files |
| `delta.enableInCommitTimestamps` | `false` |
| `delta.parquet.compression.codec` | `snappy`; also `gzip`, `zstd`, `lz4_raw` and `none` |

`create_table` also accepts `delta.logRetentionDuration`, for other writers.

### Tables that Plasma does not write to

`TableWriter.new` refuses a table if a write could damage it. The error names the reason:

- column mapping, CHECK constraints, column invariants, generated columns or identity columns
- the change data feed, row tracking, type widening, Iceberg compatibility or the universal format
- a column of type `void`, or only partition columns
- a writer version above 7, or a writer feature that Plasma does not know

## Tables that give an error

Plasma refuses to read a table if it could give wrong rows. The error names the reason.

- The table uses a reader feature other than `columnMapping`, `deletionVectors`, `timestampNtz`,
  `v2Checkpoint` and `vacuumProtocolCheck`.
- The reader version is above 3, or the files are not Parquet.
- A data file or deletion vector has an absolute path, or a path that leads out of the table folder. A
  removed file with an absolute path is also an error, unless the log shows that it was added with the same
  path.

A file of the log can have up to 4 GiB.
