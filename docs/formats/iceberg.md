# Apache Iceberg

:::{note}
Status: `pkg/formats/iceberg` reads v1 and v2 tables written by other engines: the metadata JSON, the
Avro manifest lists and manifests, and it prunes data files with their partition values and column
statistics. It cannot write tables, read delete files, or scan from SQL and Python yet.
:::

## Open a table

```text
provide { objstore.Local(objstore.LocalRoot.open("/data/warehouse")?) } {
    let table = plasma.formats.iceberg.Table.open("db/events")?
    let snapshot = table.current()? ?? table.snapshot(3051729675574597004)?
}
```

`Table.open` takes the folder of the table in the [object store](storage.md); `""` is the root of the
store. It lists the folder's `metadata/` directory, follows `version-hint.text` when there is one, and
reads the newest `*.metadata.json` (an error if the hint names a version whose file is gone).
`Table.open_metadata(root, name)` reads one named metadata file.

The table has its `metadata`: the `format-version` (1 or 2), `table-uuid`, `location`, the schemas
with their field ids, the partition specs with their transforms, the properties, and the `snapshots`
with their ids, sequence numbers, timestamps, manifest lists and summaries.

A path that the metadata or a manifest writes is read relative to the table folder: a path under the
table's `location` is taken relative to it, a relative path as it is, and a path outside the
location is an error. A path that is already a store key is kept.

## Snapshots and time travel

```text
let s = table.snapshot(3051729675574597004)?              // by snapshot id
let s = table.snapshot_at(1700000200000)?              // newest snapshot committed at or before a time, in milliseconds
let s = table.current()?                                 // the current snapshot, or .None if the table has none
```

A `Snapshot` has its id, sequence number and timestamp, the schema of its `schema-id` (the current one
if it names none), the default partition spec, the summary, the `manifests` its manifest list names,
and the `files` those manifests add or keep. Reading a snapshot reads its manifest list, then every
data manifest of the list: entries that record a deletion (`status` 2) and delete-file entries are left
out, and so are delete manifests. A manifest is read with the partition spec its list entry names, and
its statistics are keyed by field id, so a column that was renamed still matches; statistics of fields
the schema no longer has are left out.

Each `DataFile` has its `path` as the manifest writes it, its `format`, `record_count`, `size`, its
`partition` values keyed by the partition field id, the per-column counts, and the `lower_bounds`
and `upper_bounds` decoded with the type of the field they belong to. `file_key(i)` gives the store
key of `files[i]`.

## Skipping files

A read can skip the files that cannot have a matching row, from the partition values and the column
statistics of the manifests, like other Iceberg readers do:

```text
let filter = plasma.formats.iceberg.Filter.and([
    plasma.formats.iceberg.Filter.compare("region", .Eq, .Text("eu")),
    plasma.formats.iceberg.Filter.compare("id", .Gt, .Integer(1_000)),
])
let pruning = snapshot.prune(filter)?
for i in pruning.files {
    let key = snapshot.file_key(i)?
}
```

A `Filter` is a predicate on the rows: `Filter.compare(column, op, value)` with one of the operators
`.Eq`, `.NotEq`, `.Lt`, `.LtEq`, `.Gt`, `.GtEq`, `Filter.is_null(column, negated)` for `IS NULL` and
`IS NOT NULL`, and `Filter.and`, `Filter.or` and `Filter.not` to combine them. `Filter.all()` is true for
every row and `Filter.none()` for none. A column is named as in the table schema; a field of a struct is
`outer.inner`. Naming a column that the schema does not have is an error.

`prune(filter)` gives a `Pruning`: the indices of the files that may have a matching row, the indices of
the skipped files, and the sum of their sizes. A file is skipped only when no row of it can make the
filter true:

- A column partitioned with the `identity` transform has one value for all rows of its file, so a
  comparison with the partition value decides for the whole file. A null partition value makes every
  comparison unknown, so such a file is skipped by `=` and by `IS NOT NULL`, and kept by `IS NULL`. A
  column partitioned with another transform (`year`, `day`, `bucket[N]`, `truncate[N]`, `void`) is only
  pruned by its column statistics.
- For another column, the minimum and maximum of the file decide: `id > 100` skips a file whose maximum
  is 100 or less. The null count decides `IS NULL` and `IS NOT NULL`, and a comparison with a value that
  every row is null for. A file whose statistics are missing, or name no bound for the column, is never
  skipped because of them.
- A file whose `record_count` is zero is always skipped.

Values compare across the numeric types, so an integer column can be pruned with a double literal.
Texts compare byte by byte. A value that cannot be ordered, such as NaN, never prunes.

## Types

| Iceberg | In a `Filter` value |
|---|---|
| `boolean` | `.Boolean` |
| `int`, `long` | `.Integer` |
| `float`, `double` | `.Float`, `.Double` |
| `decimal(p, s)` | `.Decimal`, the unscaled value |
| `date` | `.Date`, days since 1970-01-01 |
| `time` | `.Time`, microseconds since midnight |
| `timestamp`, `timestamptz` | `.Timestamp`, microseconds since 1970-01-01 |
| `string` | `.Text` |
| `uuid`, `fixed[n]`, `binary` | `.Binary` |

## How the fixtures are made

The unit tests read the tables in `pkg/formats/iceberg/testdata/tables`: `events_v1` and `events_v2`
are written by pyiceberg (v1 and v2, the latter with a schema change), and `handmade_v2` is built by
hand with exactly known manifest entries. `pkg/formats/iceberg/testdata/generate.py` regenerates
them.
