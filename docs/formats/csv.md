# CSV

:::{note}
Status: `pkg/formats/csv` reads CSV into record batches. It has no Python or SQL API yet, reads the
whole file into memory first, and runs on one thread
([#93](https://github.com/frivol-io/plasma/issues/93)). Writing is
[#92](https://github.com/frivol-io/plasma/issues/92).
:::

The reader follows [RFC 4180](https://www.rfc-editor.org/rfc/rfc4180) and reports input that breaks
its quoting or row rules instead of guessing.

## Reading a file

```text
let r = plasma.formats.csv.Reader.open("orders.csv", .None, .{})?
while r.next_batch()? is .Some(batch) {
    ...
}
```

`Reader.open(path, schema, options)` reads a local file. `Reader.new(source, data, schema, options)`
takes bytes that are already in memory; `source` is the name used in errors. `Reader.schema()` gives
the schema. `next_batch()` returns `.None` after the last row.

Without a schema, the types are [inferred](#inferring-a-schema).

## Options

| `ReadOptions` | Default | Meaning |
|---|---|---|
| `dialect` | see below | How the text is laid out |
| `batch_rows` | 2048 | Most rows in one batch. A batch also ends after 64 MiB of text |
| `sample_rows` | 1000 | Rows read to infer a schema |

| `Dialect` | Default | Meaning |
|---|---|---|
| `delimiter` | `,` | One ASCII character between fields |
| `quote` | `"` | One ASCII character around fields, or `.None` to treat quotes as text |
| `header` | true | The first row holds the column names |
| `null_text` | empty | The unquoted text that means null |
| `trailing_delimiter` | false | Every row ends with an extra delimiter |

`Dialect.tpch()` reads the `.tbl` files that TPC-H's `dbgen` writes: `|` as delimiter, one after
every row, no header and no quotes.

## Rows and fields

- Rows end with LF or CRLF; the last row may leave it out. A CR without LF outside quotes is an error.
- A field that contains the delimiter, a quote or a line break must be in quotes, with quotes inside
  it doubled. A quote in the middle of an unquoted field is an error, and so is text after a closing
  quote.
- Every row must have the same number of fields.
- Spaces are part of the field.
- Blank lines are skipped. In a file with one column, a blank line after the header is a row with an
  empty field.
- Text must be UTF-8. A byte order mark at the start is skipped.

When you give both a schema and a header, the names must match in the same order. Without a header
or a schema, columns are named `column_1`, `column_2` and so on. Duplicate names are kept.

## Nulls and empty strings

Only an unquoted field that equals `null_text` is null. A quoted field never is.

| Field | `null_text` empty (default) | `null_text: "NULL"` |
|---|---|---|
| nothing | null | empty string |
| `""` | empty string | empty string |
| `NULL` | the text `NULL` | null |
| `"NULL"` | the text `NULL` | the text `NULL` |

An empty string in a column that is not text is an error. So is a null in a column that is not nullable.

## Types

A value that its type cannot hold is an error. The reader never rounds a decimal, drops part of a
timestamp or turns a bad value into null.

| Type | Accepted text |
|---|---|
| `Boolean` | `true`, `false`, `t`, `f` in any case, `1`, `0` |
| Integers | Digits with an optional sign |
| `Float32`, `Float64` | Decimal or exponent notation, rounded to the nearest value; `inf`, `infinity`, `nan` in any case. A number too large for the type is an error |
| `Decimal128` | Digits with an optional sign and point, no exponent. Extra decimal places must be zeros |
| `Date32`, `Date64` | `YYYY-MM-DD` |
| `Timestamp` | A date, or a date and time separated by a space or `T`: `HH:MM`, `HH:MM:SS` or `HH:MM:SS.f`. Extra fraction digits must be zeros |
| `Utf8`, `LargeUtf8`, `Utf8View` | Any UTF-8 text |

A `Timestamp` with a time zone needs an offset on every value (`Z`, `+02`, `+0200` or `+02:00`) and
stores UTC. One without a time zone rejects offsets.

Time, duration and binary columns are not supported; read them as `Utf8`.

## Inferring a schema

The reader looks at the first `sample_rows` rows and gives each column the first type that fits all
its values, quoted or not. Nulls are ignored.

| Values in the sample | Type |
|---|---|
| `true` and `false` | `Boolean` |
| Whole numbers | `Int64` |
| Numbers, some with a point or exponent | `Float64` |
| Dates | `Date32` |
| Timestamps, or a mix with dates | `Timestamp` in microseconds |
| Timestamps that all have an offset | `Timestamp` in microseconds, `UTC` |
| Anything else, or only nulls | `Utf8` |

These stay text, because a number or timestamp would lose something: numbers with leading zeros
(`00123`), whole numbers outside `Int64`, `nan` and `inf`, and timestamps finer than a microsecond.
A column that mixes fractions with whole numbers beyond 2^53 is text too, because `Float64` cannot
hold every whole number of that size. Numbers with a point or exponent are rounded to the nearest
`Float64`.
Decimals are never inferred; ask for `Decimal128` in a schema when you need exact values.

The same rules hold after the sample. A later value that inference would not read as the column's
type is an error that says so, even if a schema with that type would accept it: `00123` in an `Int64`
column, `nan` in a `Float64` column, or `1` in a `Boolean` column. Give a schema or raise
`sample_rows` to fix it.

## Errors

Errors name the file, line and column:

```text
orders.csv:4:1: column `n`: `three` is not an Int64 (-9223372036854775808 to 9223372036854775807)
```

Lines count every line feed, including those inside quotes. Columns count characters from 1 and
point at the start of the bad field, or at the place where the row stops making sense. The reader
reports the first bad row in the file, and keeps failing with it if you call `next_batch()` again.
Within a row, a mistake in the quoting or the number of fields is reported before a bad value.
