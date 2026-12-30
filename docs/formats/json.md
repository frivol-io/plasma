# JSON

:::{note}
Status: `pkg/formats/json` reads NDJSON (one JSON object per line) or a top-level JSON array into record batches with schema
inference from a sample, and writes record batches as NDJSON or a JSON array. Nested objects and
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
