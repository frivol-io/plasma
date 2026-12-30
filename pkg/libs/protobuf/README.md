# protobuf

Reads and writes the [protobuf wire format](https://protobuf.dev/programming-guides/encoding/):
base-128 varints, field tags, and the fixed 32/64-bit and length-delimited wire types. There is no
code generator: you write one small function per message, calling one `*_field` method per field.
The package depends only on Blood's standard library.

It covers what proto3 uses: varint (bool, int32, int64, uint32, uint64, enum), fixed32/fixed64,
signed zig-zag is *not* needed because Plasma writes signed values as their two's-complement
varint, strings, bytes and nested messages, plus skipping unknown fields so a newer producer's
message still reads. Groups (wire types 3 and 4) are refused: nothing in proto3 uses them.

This is what `pkg/planner/substrait` uses to encode Substrait `Plan` messages without generated
code; see `docs/internals/substrait.md`.

## Example

```blood
let w = protobuf.Writer.new()
w.varint_field(1, 300)
w.str_field(2, "hi")
let bytes = w.into_vec()
assert bytes == [0x08, 0xac, 0x02, 0x12, 0x02, 0x68, 0x69]

let r = protobuf.Reader.new(bytes)
assert r.next_tag()? == .Some((1, .Varint))
assert r.varint()? == 300
```
