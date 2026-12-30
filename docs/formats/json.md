# JSON

:::{note}
Status: `pkg/formats/json` reads NDJSON (one JSON object per line) or a top-level JSON array into record batches with schema
inference from a sample, in parallel chunks on all workers, and writes record batches as NDJSON or a JSON array. Nested objects and
arrays are currently read as raw JSON text; Struct and List columns arrive in a follow-up. There is
no Python or SQL API yet.
:::

## Reading NDJSON

```text
let r = plasma.formats.json.Reader.new("events.ndjson", data, plasma.formats.json.ReadOptions {})?
// For a top-level JSON array: ReadOptions { format: .Array, .. }
while r.next_batch()? is .Some(batch) {
    ...
}
```

`Reader.new` infers the schema from up to `sample_rows` lines (default 100). Each line must be a
single JSON object; anything else is an error naming the file and line.

| `ReadOptions` | Default | Meaning |
|---|---|---|
| `sample_rows` | 100 | Lines sampled for schema inference |
| `batch_rows` | 2048 | Most rows in one batch |
| `schema` | none | Use this schema instead of inferring it; values are cast to the column types |

### On all cores

`plasma.exec.operators.read_json(source, data, options, settings)` reads NDJSON on every worker. It infers
the schema once with `schema_of`, cuts the data where lines end into pieces of about 1 MiB with
`ndjson_chunks`, and each worker reads whole pieces with `read_lines`. The batches come back in the order
of the file. A batch never spans two pieces, so the batches are the same on one worker or many, though
smaller near the ends of pieces than those of one `Reader`. An error names the line in the whole file;
with several, the first piece's error wins. A JSON array is read on one worker. `settings.workers` and
`PLASMA_MAX_THREADS` cap the workers as for queries.

## Reading in chunks

```text
let layout = plasma.formats.json.Layout.of("events.ndjson", data, plasma.formats.json.ReadOptions {}, 1 << 20)?
for c in layout.chunks {
    let r = plasma.formats.json.ChunkReader.new("events.ndjson", data, layout, c, 2048)
    while r.next_batch()? is .Some(batch) {
        ...
    }
}
```

`Layout.of(source, data, options, chunk_bytes)` infers the schema from the first `sample_rows` lines,
like `Reader.new`, and cuts the buffer into `chunks` of at least `chunk_bytes` bytes that end after
a line end: a cut that would fall inside a line moves forward to the end of that line, so no line is
split between two chunks. `rows` counts the lines that end in the buffer. A raw line feed inside a
JSON string is invalid, so every line feed in the buffer ends a line. A top-level JSON array is a
single chunk, so it is read on one worker.

Cutting looks only at line feeds, so the lines are checked when a chunk is read.
`ChunkReader.new(source, data, layout, chunk, batch_rows)` reads one chunk of the whole buffer `data`,
which starts on line `chunk.line`, and errors name the line in the file. The chunks can be read in any
order and at the same time, each on its own worker; read them back in chunk order to get the rows in
file order.

The executor reads a whole NDJSON buffer this way, with one chunk per morsel, so every worker parses:

```text
let batches = plasma.exec.operators.read_ndjson("events.ndjson", data, plasma.formats.json.ReadOptions {}, settings)?
```

`read_ndjson` uses all workers of `settings` by default (`workers = 0`), and returns the batches in
chunk order, exactly as one `Reader` over the whole buffer returns them: 1 worker and N workers give
the same batches in the same order.

## Type inference

| JSON | Arrow |
|---|---|
| `true` / `false` | Boolean |
| integer that fits in 64 bits | Int64 |
| number with fraction or exponent, or integer overflowing 64 bits | Float64 |
| string | Utf8 |
| `null` | null in any column |
| object, array | Struct and List columns when `schema` says so, otherwise Utf8 (raw JSON text) |

When a column sees mixed types across the sample, the type widens: int + float becomes Float64,
and any other conflict becomes Utf8. A field missing from a line reads as null.

Objects and arrays can be nested 512 levels deep. Anything deeper is an error.

## Damaged lines

A line that is not valid JSON, is not an object, or has trailing bytes after the value gives an
error with the file name and line number. After an error, every later call to `next_batch()` fails
too.

## Writing

```text
let w = plasma.formats.json.Writer.new(schema, plasma.formats.json.Format.Ndjson)?
w.write_batch(batch, mut out)?
w.finish(mut out)
```

`Format.Ndjson` writes one JSON object per line. `Format.Array` writes a single JSON array.
`w.at_row(rows)` and `plasma.exec.operators.write_json(path, schema, format, batches, settings)` encode
batches on all workers as for [CSV](csv.md#writing), with the same bytes as one writer.
Boolean, integer, float and string columns are supported; NaN and Infinity are rejected because
JSON has no representation for them. Strings are escaped per RFC 8259.

Dates and timestamps are written as ISO 8601 text, decimals as bare JSON numbers, binary as
base64 strings, and dictionaries, lists, fixed-size lists, maps and structs as nested JSON.
Time, duration and timestamp-with-time-zone columns are rejected with an error that says to cast
them to text first. Read such a file back with `ReadOptions { schema: ..., .. }` to round-trip
the types.
