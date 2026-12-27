# Data types

Plasma stores data in the [Arrow columnar format](https://arrow.apache.org/docs/format/Columnar.html).
These are the Arrow types it can hold in memory. The [SQL data types](../sql/data-types.md) page
lists the SQL type each one maps to.

| Arrow type | Holds |
|---|---|
| `Boolean` | true or false |
| `Int8` to `Int64`, `UInt8` to `UInt64` | signed and unsigned integers |
| `Float32`, `Float64` | floating point numbers |
| `Decimal128(p, s)` | exact numbers with up to 38 digits |
| `Date32`, `Date64` | calendar days |
| `Time32`, `Time64` | times of day |
| `Timestamp`, with or without a time zone | dates and times |
| `Duration` | lengths of time |
| `Utf8`, `LargeUtf8`, `Utf8View` | UTF-8 text |
| `Binary`, `LargeBinary`, `BinaryView` | bytes |
| `List`, `LargeList` | a list of values of one type per row, of any length |
| `FixedSizeList(n)` | a list of exactly `n` values per row |
| `Struct` | named fields per row, each with its own type |
| `Map` | key-value pairs per row; keys are never null |
| `Dictionary(key, value)` | values of one type stored once, with an integer key per row |

Nested types (`List`, `LargeList`, `FixedSizeList`, `Struct` and `Map`) can nest to any depth, for
example a list of structs that hold maps. Plasma can build, slice, filter and reorder them, but
SQL, casts, sorting, grouping, CSV, Parquet and the C API don't accept them yet. Using one there
gives an error that names the nested type.

A `Dictionary` column stores each distinct value once and gives every row an integer key into
those values. It saves memory when a column repeats a few values many times. Plasma can encode a
column as a dictionary, decode it back, and give dictionaries from different batches one shared
set of values. Casts decode a dictionary first. SQL, sorting, grouping, CSV, Parquet and the C API
don't accept dictionaries yet; decode them first.
