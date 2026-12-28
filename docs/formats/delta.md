# Delta Lake

:::{note}
Status: `pkg/formats/delta` finds a version of a table and reads its rows. Writing is not supported yet, and
there is no SQL or Python API.
:::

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

## Tables that give an error

Plasma refuses a table if it could give wrong rows. The error names the reason.

- The table uses a reader feature other than `columnMapping`, `deletionVectors`, `timestampNtz`,
  `v2Checkpoint` and `vacuumProtocolCheck`.
- The reader version is above 3, or the files are not Parquet.
- A data file or deletion vector has an absolute path, or a path that leads out of the table folder. A
  removed file with an absolute path is also an error, unless the log shows that it was added with the same
  path.

A file of the log can have up to 4 GiB.
