# Parquet

:::{note}
This page describes the Blood API, `pkg/formats/parquet`. From Python, see
[Reading data](../user-guide/reading-data.md#parquet). The reader takes bytes that are already in memory: the
whole file, or the parts of it that a read needs.
:::

## Reading a file

```text
let file = std.sys.Fs.read("orders.parquet")?
let metadata = plasma.formats.parquet.read_metadata(
    file,
    plasma.formats.parquet.DEFAULT_MAX_MEMORY,
)?
let options = plasma.formats.parquet.ReadOptions {
    columns: .Some(["id", "price"]),
}
let r = plasma.formats.parquet.Reader.new(file, metadata, options)?
while r.next_batch()? is .Some(batch) {
    ...
}
```

`read_metadata` reads the footer: the columns, the row groups and where their data is.
`Reader.schema()` gives the schema of the batches. `next_batch()` returns `.None` after the last
row. Several readers can share one `FileMetadata`. A reader that reads several row groups keeps
one set of read buffers: it returns the decompression buffers of a row group to a pool keyed by
their size and takes them back for the next, instead of allocating new ones per row group.

A string column whose pages are all dictionary-encoded and that has at least four rows per
dictionary value comes back as a `Dictionary(UInt32, Utf8)` array under its plain `Utf8` field,
with one u32 code per row instead of the string; the dictionary values are the `values` array.
A batch that mixes dictionary and plain pages, or that has fewer rows per value, decodes to plain
strings. Other column types always decode.

With `string_views: true` the UTF-8 string columns of flat fields come back as `Utf8View` arrays under
`Utf8View` fields, and a column that stays a dictionary as `Dictionary(UInt32, Utf8View)`. The strings of a
dictionary page then turn into views once per column chunk, with their UTF-8 checked once, and each row takes
the 16-byte view of its code instead of a copy of its bytes. A dictionary value that is not valid UTF-8 is an
error only in a batch that has a row with that value.

| `ReadOptions` | Default | Meaning |
|---|---|---|
| `columns` | all | Names of top-level columns, in the order you want them |
| `row_groups` | all | Positions of row groups, in the order you want them |
| `row_range` | all rows | Rows `start` to `end` of each row group to read, without `end` |
| `batch_rows` | 2048 | Most rows in one batch. A batch also ends at the end of a row group |
| `verify_checksums` | true | Check the checksum of each page that has one |
| `max_memory` | 1 GiB | Most bytes of decompressed pages, dictionaries and output to hold at once |
| `wide_timestamp_unit` | see [below](#timestamps-in-96-bits) | Unit for timestamps stored in 96 bits |
| `condition` | none | Skip data in which no row can meet this. See [Skipping data](#skipping-data) |
| `filter_rows` | false | Leave out rows that do not meet `condition` too. See [Filtering rows](#filtering-rows) |
| `group_rows` | all | Only these rows of each row group. See [Rows of a row group](#rows-of-a-row-group) |
| `string_views` | false | Read the UTF-8 strings of flat columns as `Utf8View` arrays, as described above |

Nested columns read as Arrow `List`, `Map` and `Struct` arrays: groups become structs, `LIST`-annotated
groups become lists (the standard 3-level encoding and two-level repeated fields), `MAP`-annotated groups
become maps, and definition and repetition levels rebuild nulls, empty lists and nesting. Other encodings
of lists and maps, and maps whose keys are optional, are rejected with an error that names the column. So
are columns nested more than 100 levels deep.

### Parts of a file

A reader does not need the whole file. `FileBytes.parts(first, first_at, second, second_at, len)` describes two
pieces of a file of `len` bytes, each with its offset in the file, and `read_metadata_from`, `Reader.over` and
`table_statistics_from` take one in place of the whole file. To read one row group, keep the tail of the file in
memory and load the row group's bytes:

```text
let start = plasma.formats.parquet.footer_start(last_8_bytes, len)?
let metadata = plasma.formats.parquet.read_metadata_from(
    FileBytes.parts(first_4_bytes, 0, footer, start, len),
    max,
)?
let tail_at = metadata.tail_start(start)
let (group_at, group_end) = metadata.group_span(g, len)
let bytes = FileBytes.parts(group, group_at, tail, tail_at, len)
let r = plasma.formats.parquet.Reader.over(bytes, metadata,
    plasma.formats.parquet.ReadOptions { row_groups: .Some([g]) })?
```

`tail_start` is where the page indexes and Bloom filters written after the data start; the tail from there to the
end holds them and the footer. `group_span` is the range of bytes that holds all column chunks of row group `g`.
`needed_ranges(tail_bytes, g, options)` lists the ranges that a reader with `options` needs: the chunks of the
selected columns, and with `filter_rows` those of the condition's columns too, sorted, with chunks less than
`RANGE_GAP` (1 MiB) apart merged into one range. It is empty
when the statistics rule the row group out for `options.condition`. A reader given only the tail skips such a row
group by the same check, without reading its data. `FileBytes.ranges(parts, parts_at, tail, tail_at, len)` gives a
reader those ranges and the tail. A read that needs bytes that are in none of the pieces fails with an error.

### On all cores

`plasma.exec.operators.read_row_groups(file, metadata, options, settings)` reads a file on every
worker. Each worker takes one row group at a time and reads it with its own `Reader`, so the batches
come back in row group order, the same batches one `Reader` returns. It also sums the readers'
`counts`. `settings.workers` and `PLASMA_MAX_THREADS` cap the workers as for queries (see
[Threads](../user-guide/threads.md)). `max_memory` holds for each worker's reader, so a read can
hold up to that many times `max_memory`.

A file with fewer than two row groups per worker would leave workers idle, so its row groups are
split by column: each worker takes one column of a row group at a time, and the columns of each
batch are put back side by side. A file with one large row group and several columns therefore
reads on several workers. This needs every selected column to be flat and to have a name of its
own, and no `filter_rows` with a condition, which would make each column keep other rows; otherwise each
worker takes whole row groups. A row group skipped by its statistics counts
once, not once per column.

When even that leaves workers idle, as with a large row group of one column, each column chunk of a row group with
more than about a million rows (2^20) is split further into ranges of about that many rows, with
[`split_rows`](#rows-of-a-row-group) and `batch_rows` as the alignment, and each range is read with `group_rows` by
a task of its own. The ranges start at pages when the file has an offset index. The pieces are put back in order
into the batches of one `Reader`; only the batch in which a range starts is copied, when the range does not start
on a batch boundary. The same conditions apply as for splitting by column, and a read that sets `group_rows`
itself is not split into ranges.

### Rows of a row group

`group_rows: .Some(RowRange { start, end })` reads rows `start` to `end` of each row group, counted from its first
row, without `end`. It cuts the batches where a reader of the whole row group cuts them, so the first and the last
batch of the range can be shorter: readers of ranges that follow each other return pieces that put together give the
batches of one reader. With an offset index the reader does not read the pages before `start`. Without one it reads
the headers of those pages, which is cheap, and decodes the page that `start` falls in from its first value. A page
that starts before `start` is left out of `counts()`, as the reader of the rows before counts it, so the counts of
such readers add up to those of one reader. `group_rows` needs flat columns.

`split_rows(file, metadata, g, column, count, align)` cuts row group `g` into `count` ranges of about the same size.
Each starts at a page of `column` if the file has an offset index for it, and otherwise at a multiple of `align`.

`row_range: .Some(RowRange { start, end })` reads the same rows of each row group. Where the two differ,
`ColumnChunk.row_ranges(file, rows, target, batch_rows, max_memory)` plans ranges of about `target` rows for one
column chunk, cut at the page boundary nearest each mark when the file has an offset index for the chunk and
otherwise at the mark itself, with every cut a multiple of `batch_rows`, so pieces read in order cut the same
batches as a reader of the whole row group without copying any. The reader skips to the start of the range with the
offset index, or page header by page header without one. A range that does not start at the first row needs flat
columns.

## Skipping data

Queries do this [on their own](../user-guide/optimizing.md#data-in-parquet-files-is-skipped). With the reader you
pass the condition yourself:

```text
let options = plasma.formats.parquet.ReadOptions {
    columns: .Some(["id", "price"]),
    condition: .Some(
        .Compare {
            column: "day",
            comparison: .GreaterOrEqual,
            value: .Date(20_000),
        },
    ),
}
let r = plasma.formats.parquet.Reader.new(file, metadata, options)?
```

A condition compares a column with a value (`Compare`), or with several (`In`), or asks for nulls
(`IsNull`, `IsNotNull`). `Member { column, filter }` asks for the values of an integer column that key filter
number `filter` holds, as a hash join hands the keys of its table to the scan of the other side. The filters are
`plasma.kernels.KeyFilter`s that you lend to the reader with `Reader.with_key_filters(file, metadata, options,
filters)`, so the readers of many row groups share one copy; with no filter at that position the condition keeps
every row. It skips no data, and only filters rows with `filter_rows`. `All` and `Any` combine conditions. A column in a condition does not have to be
one of the columns you read.

**Filter the batches as well.** The reader only leaves out data in which no row can meet the condition.
Other rows that do not meet it still come back. The reader uses, in this order:

1. The statistics of each column chunk, to skip row groups.
2. Bloom filters, to skip row groups. They only help with `Equal` and `In`.
3. The page index, to skip pages. All columns skip the same rows. A column without an offset index is
   walked page by page, and the pages it does not need are not decompressed.

`Reader.counts()` tells how many row groups each step skipped, how many data pages of the columns
were read and skipped, and how many values were decoded (`values_read`, nulls included).

Comparisons follow SQL: a null meets none of them, NaN equals NaN and is larger than any other float,
and -0.0 equals 0.0. The value has to be of the column's kind. Integers and decimals compare with each
other at any scale, and times at any unit. A `Timestamp` with `utc` only compares with columns that are
adjusted to UTC.

When in doubt, the reader keeps the data. It does so for:

- a column that is nested or that the file does not have, and a value of another kind than the column;
- INT96 and 12-byte timestamps, and types whose order Plasma does not know, such as INTERVAL;
- bounds in a file that does not name their order, unless they are the deprecated `min` and `max` of
  signed integers. Those are wrong for unsigned numbers, strings and some decimals in old files;
- bounds that the type cannot hold, a minimum above the maximum, and null counts outside the row group;
- floats that may include NaN, if NaN meets the condition;
- Bloom filters for zeros, 16-bit floats, decimals in BYTE_ARRAY and values the column cannot store;
- pages, if the read includes a nested column.

### Filtering rows

With `filter_rows: true` the reader also leaves out rows of the row groups it reads. It splits the condition
at its top-level `All` into parts, and uses each part that depends on one flat column alone, whether or not the
read selects it. For each batch it decodes those filter columns first, one after another, each only for the rows
that the ones before kept, and then decodes the other columns only for the rows that all of them kept. Within a
page it walks past the values of rows it leaves out without decoding them, and with an offset index it does not
read pages that hold none of the kept rows. A filter column the read does not select is decoded on its own, and
`needed_ranges` takes its chunk as well. When all rows of a filter column in a batch come from dictionary pages,
its checks run once per dictionary value of the column chunk and each row takes the result of its code; a
filter column the read does not select is then not decoded into values at all.

The filter column that kept the smallest share of its rows so far in the row group goes first. Once the filter
columns keep more than half of the rows of a row group, the rest of it is decoded whole, as without
`filter_rows`, because walking past a few rows at a time is then slower than decoding them.

Rows that do not meet the condition can still come back: parts that use several columns filter nothing, and
neither does a row group decoded whole. Filter the batches as well. Reads with a nested column do not filter
rows.

A damaged index or Bloom filter is ignored if the damage shows. A page that does not have the rows the
index gives it is an error. Otherwise the reader has to believe what the file says about its data, and it
does not check data that it skips.

## Table statistics

`table_statistics(file, metadata)` returns what is known about a table without reading its rows, for the
[optimizer's estimates](../internals/optimizer.md#estimating-rows) and for [aggregates the footer
answers](../internals/optimizer.md#answering-aggregates-from-statistics): the number of rows, and for each
column its nulls, its lowest and highest number, and how many different values it has. Dates and times count
as numbers. The table is marked `exact`, because these come from the file itself.

Each column also gets a typed `min` and `max` when every row group says its bound is the value itself, from
`is_min_value_exact` and `is_max_value_exact` in the statistics of its chunks. Without the flag, a bound of
every type but bytes counts as exact, because a writer that leaves the flag out wrote the actual value;
a string bound may be cut short, so it needs the flag. A float column that may hold NaN gives no bound.

The number of different values comes from the statistics of a column chunk, or from the size of its
dictionary if every page uses that. Few writers fill in the first, and a chunk with many different values often has
no complete dictionary. With several row groups the number is an estimate. If their ranges do not
overlap, their numbers add up. Otherwise the row group with the most different values counts as a random sample of the column.

Anything that some row group does not say, or that skipping would not trust, is unknown. Nested columns are left out.

## Types

| Parquet | Arrow |
|---|---|
| BOOLEAN, INT32, INT64, FLOAT, DOUBLE | Boolean, Int32, Int64, Float32, Float64 |
| BYTE_ARRAY, FIXED_LEN_BYTE_ARRAY, also with BSON or UUID | Binary |
| STRING, ENUM, JSON | Utf8 |
| INTEGER | Int8 to Int64 and UInt8 to UInt64 |
| DECIMAL up to 38 digits | Decimal128. More digits are an error |
| DATE | Date32 |
| TIME | Time32 for milliseconds, Time64 for microseconds and nanoseconds |
| TIMESTAMP | Timestamp, with time zone `UTC` if it is adjusted to UTC |
| INT96 | Timestamp without time zone |
| FLOAT16 | Float32, because Plasma has no 16-bit float. No value changes |

Other annotations, and annotations that the format does not allow on the physical type, are ignored.
So is the Arrow schema that some writers store in the file. A field ID becomes the field metadata
`PARQUET:field_id`. The IDs of nested fields are in `metadata.columns[i].children`.

### Timestamps in 96 bits

INT96 and 12-byte TIMESTAMP values can be too large for the 64 bits that Arrow has. They are read as
nanoseconds and as the unit of the column. A value that does not fit is an error; set
`wide_timestamp_unit` to a coarser unit to read it. Values are then rounded down.

## Encodings and compression

| | Supported | Not supported |
|---|---|---|
| Encodings | PLAIN, RLE, BIT_PACKED (levels), PLAIN_DICTIONARY, RLE_DICTIONARY, DELTA_BINARY_PACKED, DELTA_LENGTH_BYTE_ARRAY, DELTA_BYTE_ARRAY, BYTE_STREAM_SPLIT, ALP | |
| Compression | none, Snappy, gzip, Zstandard, LZ4_RAW, LZ4, Brotli | LZO |
| Pages | versions 1 and 2 | encrypted columns and footers |

LZ4 is the deprecated codec that writers disagreed on. Plasma reads all three forms: Hadoop's
framing, LZ4 frames and bare blocks.

## Damaged files

A file that breaks the format gives an error with the row group, the column and the position of the
page. After an error, every later call to `next_batch()` fails too.

A small file can describe a huge amount of data. Every page, dictionary and batch is therefore
counted against `max_memory` before it is decoded. The count covers the decoded data, not every
buffer, so the process uses somewhat more. If a valid file reaches the limit, lower `batch_rows` or
read fewer columns at once.

The reader accepts two common mistakes of older writers: a row count in the footer that differs from
the row groups, and a column chunk size that leaves out the header of the dictionary page.

## Writing a file

```text
let options = plasma.formats.parquet.WriteOptions {
    compression: .Zstd,
}
let w = plasma.formats.parquet.Writer.new(schema, options)?
for batch in batches {
    w.write(batch)?
    file.append(w.take_output())
}
file.append(w.finish()?)
```

The writer makes bytes and does no I/O. `take_output()` returns the bytes that are ready; store them
in the order you get them. `finish()` returns the rest of the file, which cannot be read without it.
`flush()` ends the current row group, and `buffered_bytes()` tells how much is in memory. After an error the file cannot be finished.

| `WriteOptions` | Default | Meaning |
|---|---|---|
| `compression` | `.Snappy` | `.Uncompressed`, `.Snappy`, `.Gzip`, `.Zstd` or `.Lz4Raw` |
| `row_group_rows` | 1,048,576 | Most rows in a row group |
| `row_group_bytes` | 128 MiB | End the row group when this much of it is waiting in memory |
| `page_rows` | 20,480 | Most rows in a page. In a nested column, list items count as rows |
| `page_bytes` | 1 MiB | Most plain bytes in a page. A larger value gets a page of its own |
| `dictionary_bytes` | 1 MiB | Most bytes in the dictionary of a column chunk. 0 turns dictionaries off |
| `statistics` | true | Write statistics for each column chunk |
| `statistics_bytes` | 64 | Longest string to store as minimum or maximum |

Brotli, LZO and the deprecated LZ4 codec cannot be chosen.

### Writing on all cores

`w.encode_field(field, batches, parts)` encodes one column of a row group, the rows that `parts` pick from
`batches`, without changing the writer, so several columns and row groups can be encoded at the same time.
`w.add_group(fields)` then adds the row group, one encoded field per column in order. The file has the
bytes that `write` gives for the same row groups. A file takes row groups from `write` or from `add_group`,
not both.

`plasma.exec.operators.write_parquet(path, schema, options, batches, settings)` writes a file that way on
all workers. It ends a row group after `row_group_rows` rows, or once its rows take `row_group_bytes` in
memory as Arrow arrays, so the bytes do not depend on the number of workers. The Python sinks
write through it.

### Memory

Parquet stores a row group column by column, so the writer keeps the encoded pages and dictionaries of
the current row group. It checks their size every 2,048 rows. Buffers double as they grow, so peak use
is about three times `row_group_bytes`: writing random integers with the default of 128 MiB peaked at
330 MiB for 640 MB and for 1.3 GB of output. Large strings add to that, because the values of
2,048 rows are copied at a time. Bytes that you do not take stay in memory too, and so does a small
summary of every column chunk, for the footer.

### Written types

Arrow types are written as the [table above](#types) pairs them, with these additions:

- Timestamps are never written as INT96.
- All string and binary layouts are written as BYTE_ARRAY and read back as Utf8 or Binary.
- Decimals use INT32 up to 9 digits, INT64 up to 18 and FIXED_LEN_BYTE_ARRAY above that. A value with
  more digits than its column allows is an error.
- Parquet has no seconds, so seconds become milliseconds. A value that does not fit is an error.
- Date64 becomes DATE. A value that is not a whole day is an error.
- A timestamp with a time zone is stored in UTC. The name of the zone is not stored.
- Duration columns are refused, because Parquet has no type for them.
- Two columns with the same name are refused, and so are two fields of a struct.
- Lists of all layouts become groups with the annotation LIST, in the standard 3-level encoding. The items are
  called `element`. Maps become groups with the annotation MAP. Lists of a fixed size read back as lists.
- A struct without fields is refused, because Parquet cannot store it. So are columns nested more than 100
  levels deep and dictionary-encoded columns.

A column that is nullable in the schema is OPTIONAL, and others are REQUIRED. The same goes for list items, map
values and struct fields. A null where the schema does not allow it is an error. The field metadata
`PARQUET:field_id` becomes the field ID, and schema metadata becomes key-value metadata, except
`ARROW:schema`.

### Encodings

Pages are version 1 and have a checksum. Values go into a dictionary at first. If that does not make the
first page smaller, the column chunk is written with PLAIN. If the dictionary reaches its limit later,
the rest of the column chunk is PLAIN. Booleans are always PLAIN.

### Statistics

Each column chunk gets a null count, and a minimum and maximum if it has values. They follow the order
that the format defines for the type, and the footer says so. For floats, NaN is counted and never a
bound, and a bound of zero is written as -0.0 for the minimum and +0.0 for the maximum. A string longer
than `statistics_bytes` is shortened to a bound that still holds and marked as not exact. If no such
bound exists, both are left out. There is no page index and there are no Bloom filters.
