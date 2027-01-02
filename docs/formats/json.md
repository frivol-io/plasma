# JSON

:::{note}
Status: `pkg/formats/json` reads NDJSON (one JSON object per line) or a top-level JSON array into record batches with schema
inference from a sample, in parallel chunks on all workers, and writes record batches as NDJSON or a JSON array. Nested objects and
arrays are currently read as raw JSON text; Struct and List columns arrive in a follow-up. There is
no Python or SQL API yet.
:::

## Reading NDJSON

```text
let r = plasma.formats.json.Reader.new(
    "events.ndjson",
    data,
    plasma.formats.json.ReadOptions {},
)?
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

## Reading in chunks

```text
let layout = plasma.formats.json.Layout.of(
    "events.ndjson",
    data,
    plasma.formats.json.ReadOptions {},
    1 << 20,
)?
for c in layout.chunks {
    let r = plasma.formats.json.ChunkReader.new(
        "events.ndjson",
        data,
        layout,
        c,
        2048,
    )
    while r.next_batch()? is .Some(batch) {
        ...
    }
}
```

`Layout.of(source, data, options, chunk_bytes)` infers the schema from the first `sample_rows` lines,
like `Reader.new`, and cuts the buffer into `chunks` of at least `chunk_bytes` bytes that end after
a line end: a cut that would fall inside a line moves forward to the end of that line, so no line is
split between two chunks. `rows` counts the lines that end in the buffer. A raw line feed inside a
JSON string is invalid, so every line feed in the buffer ends a line. In `Layout.of` a top-level JSON
array is a single chunk, so a buffer holds it on one worker; `FileLayout.open` below splits it.

Cutting looks only at line feeds, so the lines are checked when a chunk is read.
`ChunkReader.new(source, data, layout, chunk, batch_rows)` reads one chunk of the whole buffer `data`,
which starts on line `chunk.line`, and errors name the line in the file. The chunks can be read in any
order and at the same time, each on its own worker; read them back in chunk order to get the rows in
file order.

## Reading a file in chunks

`FileLayout.open(source, path, options, chunk_bytes)` lays out the file at `path` without holding it in
memory: it reads the file once, a block at a time, infers the schema from the head of the file that the
scan finds, and cuts it into `chunks` of at least `chunk_bytes` bytes that end where a row ends — at a
line end for NDJSON, after the comma that follows an element for a top-level JSON array, so an array
splits across chunks. `rows` counts the lines that end in the file (NDJSON) or its elements (array).

```text
let layout = plasma.formats.json.FileLayout.open(
    "events.ndjson",
    "data/events.ndjson",
    plasma.formats.json.ReadOptions {},
    1 << 20,
)?
for c in layout.chunks {
    // read the bytes c.start..c.end of the file into `bytes`
    let r = plasma.formats.json.ChunkReader.over(
        "events.ndjson",
        bytes,
        layout.schema,
        layout.options,
        c.line,
        2048,
    )
    while r.next_batch()? is .Some(batch) {
        ...
    }
}
```

`ChunkReader.over(source, data, schema, options, line, batch_rows)` reads one chunk on its own bytes:
`data` holds exactly the chunk, which starts on line `line` of the file, so errors name the line in the
file.

The executor reads a JSON file this way, a round of chunks at a time, so a file larger than the memory
limit scans under it:

```text
let batches = plasma.exec.operators.read_ndjson(
    "events.ndjson",
    "data/events.ndjson",
    plasma.formats.json.ReadOptions {},
    settings,
)?
```

`read_ndjson(source, path, options, settings)` lays the file out, then reads the bytes of a few chunks
from disk per round, on all cores at once, and parses them on the workers of `settings` (`workers = 0`
uses all). Under `settings.memory_limit` a chunk takes at most an eighth of the limit and a round at
most half of what the limit has left; a row that alone exceeds the limit is an error that says how to
raise it. It returns the batches in chunk order, exactly as one `Reader` over the whole file returns
them: 1 worker and N workers give the same rows in the same order.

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
let w = plasma.formats.json.Writer.new(
    schema,
    plasma.formats.json.Format.Ndjson,
)?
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
