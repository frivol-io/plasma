# avro

Reads [Avro 1.12](https://avro.apache.org/docs/1.12.0/specification/) object container files in
Blood. It does not depend on Plasma. There is no writer, no JSON encoding and no single-object
encoding.

## Read a file

```blood
fn print_paths(file: [u8]) needs { std.sys.Stdio } fails { avro.Error, std.sys.IoError } {
    let r = avro.Reader.open(file, avro.Limits {})?
    let path = r.schema().root().field_index("manifest_path") ?? return
    while r.next_block()? {
        for i in 0..r.len() {
            std.sys.Stdio.write_out(r.row(i).at(path).as_bytes() ?? b"")?
        }
    }
}
```

The whole file must be in memory. `next_block` decompresses and decodes one block and returns
`false` at the end of the file. A `Value` borrows from the reader and is valid until the next call.

| Call | Answer |
|---|---|
| `Reader.open(file, limits)` | reads with the schema in the file |
| `Reader.open_as(file, schema, limits)` | resolves values to your schema |
| `r.metadata(key)` | bytes of a header entry, such as Iceberg's `partition-spec` |
| `r.schema()`, `r.writer_schema()` | schema of the values, schema in the file |
| `r.len()`, `r.row(i)` | rows of the current block |

A union gives the value of its chosen branch, so a nullable field is either null or the value
itself. `v.node()` is the schema node of a record, enum or fixed value, which tells the named
branches of a union apart. `v.at(i)` is a field, array item or map value. `v.as_bytes()` borrows a
string without copying it.

## Schemas

`Schema.parse(json, limits)` reads a schema on its own. A schema is a list of nodes: node 0 is the
root, and fields, items and branches refer to nodes by number, which is how a type can contain
itself.

- `node.logical` is the logical type. An unknown or invalid one is ignored, as the specification
  asks. Values always have the underlying type: a `date` is an int.
- Every other JSON key is kept: `field.attribute("field-id")`, `node.attribute("element-id")`.
  Keys on a reference to an already defined type are dropped.
- Names must be valid Avro names, except in a file's own schema, so that files with illegal names
  can still be read. An alias in your schema can rename them.

## Schema resolution

`open_as` follows the specification's rules. Points to know:

- A value takes the first branch of your union that matches. An int read as `["double", "int"]`
  becomes a double. Put the exact type first.
- Schemas that can never match are refused by `open_as`. A union branch or enum symbol that has no
  match is an error only when a row uses it.
- Two decimals match only if precision and scale are equal. Other logical types are not compared or
  converted: milliseconds read as microseconds keep their number.

## Codecs

`null`, `deflate`, `snappy` (the checksum is verified) and `zstandard`. `bzip2` and `xz` are refused
with an `Unsupported` error. Deflate and zstandard come from Blood's standard library, and snappy
from Blood's own `snappy` package.

## Untrusted files

Damaged files fail with an `Error` that has a kind and a message with the block, row and byte. These
limits bound memory and time:

| Limit | Default | Bounds |
|---|---|---|
| `max_schema_bytes` | 1 MiB, at most 1 GiB | schema JSON |
| `max_schema_depth` | 128, at most 256 | nesting of the schema JSON |
| `max_metadata_entries` | 1024 | header entries |
| `max_block_bytes` | 64 MiB, at most 1 GiB | a block's uncompressed data |
| `max_value_depth` | 64, at most 256 | nesting of values; a nullable record uses two levels |
| `max_values` | 4,194,304, at most 1 Gi | values decoded from a block |

`max_values` counts what takes memory: every row, array item, map key, map value and record field,
including fields filled from your schema's defaults. Values that take no bytes also count when they
are skipped. `max_values` also bounds the fields and default values prepared when a file is opened,
and `max_schema_bytes` the text of enum symbols and defaults, which can repeat.

At the default limits the largest blocks we built peaked at about 300 MB (4 million strings in
63 MB of data, from a 122 kB file), and the largest schemas at about 150 MB. The file itself comes
on top. Raise `max_values` for files with very large blocks: each value takes 24 bytes once decoded
and up to twice that while decoding.

## Test files

`testdata/generate.py` wrote the files in `testdata/`. The four codec files come from fastavro
1.14.0. `manifest.avro` and `manifest-list.avro` are Iceberg v2 metadata from pyiceberg 0.12.0. The
expected values in the tests were checked against fastavro. Rerunning the script (`uv run
testdata/generate.py`, which replaces `/tmp/warehouse`) makes new identifiers, so the tests need
new values too.
