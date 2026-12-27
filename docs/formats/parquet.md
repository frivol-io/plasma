# Parquet

:::{note}
Status: `pkg/formats/parquet` reads flat columns into record batches. It has no Python or SQL API
yet, works on a file that is already in memory, and runs on one thread. Not there yet: skipping data
with statistics ([#98](https://github.com/frivol-io/plasma/issues/98)), writing
([#99](https://github.com/frivol-io/plasma/issues/99)) and nested columns
([#100](https://github.com/frivol-io/plasma/issues/100)).
:::

## Reading a file

```text
let file = std.sys.Fs.read("orders.parquet")?
let metadata = plasma.formats.parquet.read_metadata(file, plasma.formats.parquet.DEFAULT_MAX_MEMORY)?
let r = plasma.formats.parquet.Reader.new(file, metadata, plasma.formats.parquet.ReadOptions {
    columns: .Some(["id", "price"]),
})?
while r.next_batch()? is .Some(batch) {
    ...
}
```

`read_metadata` reads the footer: the columns, the row groups and where their data is.
`Reader.schema()` gives the schema of the batches. `next_batch()` returns `.None` after the last
row. Several readers can share one `FileMetadata`.

| `ReadOptions` | Default | Meaning |
|---|---|---|
| `columns` | all | Names of top-level columns, in the order you want them |
| `row_groups` | all | Positions of row groups, in the order you want them |
| `batch_rows` | 2048 | Most rows in one batch. A batch also ends at the end of a row group |
| `verify_checksums` | true | Check the checksum of each page that has one |
| `max_memory` | 1 GiB | Most bytes of decompressed pages, dictionaries and output to hold at once |
| `wide_timestamp_unit` | see [below](#timestamps-in-96-bits) | Unit for timestamps stored in 96 bits |

Selecting a nested or repeated column is an error that names it. The flat columns of the same file
can still be read, so list them in `columns`.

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
`PARQUET:field_id`.

### Timestamps in 96 bits

INT96 and 12-byte TIMESTAMP values can be too large for the 64 bits that Arrow has. They are read as
nanoseconds and as the unit of the column. A value that does not fit is an error; set
`wide_timestamp_unit` to a coarser unit to read it. Values are then rounded down.

## Encodings and compression

| | Supported | Not supported |
|---|---|---|
| Encodings | PLAIN, RLE, BIT_PACKED (levels), PLAIN_DICTIONARY, RLE_DICTIONARY, DELTA_BINARY_PACKED, DELTA_LENGTH_BYTE_ARRAY, DELTA_BYTE_ARRAY, BYTE_STREAM_SPLIT, ALP | |
| Compression | none, Snappy, gzip, Zstandard, LZ4_RAW, LZ4 | Brotli, LZO |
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
