# thrift

Reads and writes the [Thrift compact protocol](https://github.com/apache/thrift/blob/master/doc/specs/thrift-compact-protocol.md),
the encoding of Parquet metadata. There is no code generator: you write one small function per
struct. The package depends only on Blood's standard library.

It covers structs, unions, lists, sets, maps, booleans, `i8` to `i64`, doubles, strings, binary and
UUIDs. It does not cover the binary protocol or `.thrift` files.

`message.blood` adds the RPC layer on top of the codec: the compact protocol message header
(`write_message_begin`/`read_message_begin`), `TApplicationException` bodies, and the
TFramedTransport framing (`frame_of`/`split_frame`). `transport.blood` defines the
`Transport` service — one `call` sends one framed message and returns the framed reply — with
`Transport.Stub`, a deterministic in-memory provider (plus its `TransportStubCtrl` inspection
service) for tests, and any package can write its own layer (a socket, an HTTP endpoint).

## Example

```blood
priv struct Location {
    offset: i64,
    sizes: Vec<i32>,
}

priv fn read_location(mut r: thrift.Reader) -> Location fails { thrift.Error } {
    let loc = Location { offset: 0, sizes: [] }
    r.begin_struct()?
    while r.next_field()? is .Some(field) {
        match field.id {
            1 => loc.offset = r.read_i64()?,
            2 => {
                let n = r.begin_list()?.len
                loc.sizes = r.new_vec<i32>(n)?
                for _ in 0..n {
                    loc.sizes.push(r.read_i32()?)
                }
            },
            _ => {},
        }
    }
    loc
}

priv fn write_location(mut w: thrift.Writer, loc: Location) fails { thrift.Error } {
    w.begin_struct()?
    w.field(1)?
    w.write_i64(loc.offset)?
    w.field(2)?
    w.begin_list(.I32, loc.sizes.len())?
    for size in loc.sizes {
        w.write_i32(size)?
    }
    w.end_struct()?
}
```

## Reading

- `Reader.new(bytes)` borrows the input. Read a struct with `begin_struct`, then call `next_field`
  until it returns `.None`, which also closes the struct. A field you do not read is skipped.
- `begin_list`, `begin_set` and `begin_map` return the number of elements. Read exactly that many;
  there is no matching end call. Use `skip` for elements you do not want.
- `begin_union` returns the one field that is set, and `end_union` checks that there is no other.
- Each read checks the type on the wire. A mismatch fails with `WrongType` and consumes nothing, so
  you can `skip` the value. After any other error, stop using the reader.
- A top-level value has no type on the wire, so the reader trusts the method you call. Several
  values can follow each other in one input; `position` says where the last one ended.
- `read_binary` returns a view that lasts until the next call on the reader. Use `.to_vec()` to keep
  it. `read_string` checks UTF-8 and returns an owned `str`.
- The reader does not check for missing or repeated fields. That is up to your function.

## Writing

`Writer` mirrors `Reader`. Call `field(id)` before each value in a struct, and close structs with
`end_struct`. Announce the length of a list, set or map up front. `finish` returns the bytes and
fails if anything is unfinished. `Writer.append_to(bytes)` continues an existing buffer. The writer
does not check that a union has one field.

## Untrusted input

Malformed input gives an `Error` with a kind, a byte offset and a message.

| Kind | Meaning |
|---|---|
| `Truncated` | The input ends too early, or a size claims more than the bytes that remain |
| `Malformed` | The bytes are not valid compact protocol |
| `WrongType` | The value has another type than the one you asked for |
| `LimitExceeded` | A limit was reached |
| `Misuse` | The calls are in the wrong order |

`Reader.with_limits` sets two limits:

- `max_depth` (64): how deeply structs, lists, sets and maps may nest.
- `max_alloc` (256 MiB): total memory for the decoded data. `read_string` counts towards it, and so
  does `new_vec`, which reserves room for a list. If you allocate per element in another way, call
  `charge` with the size first: a list of empty structs takes one byte per element in the input but
  much more in memory.

## Tests

`parquet_tests.blood` holds the footers of four files from
[apache/parquet-testing](https://github.com/apache/parquet-testing) (Apache License 2.0) and the
start of an encrypted one. `message_tests.blood` checks the message header and framing against
the byte sequences of the [compact protocol spec](https://github.com/apache/thrift/blob/master/doc/specs/thrift-compact-protocol.md);
`transport_tests.blood` exercises the stub.
