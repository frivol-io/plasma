# Columnar layout

`pkg/core/columnar` holds data in the [Arrow columnar format](https://arrow.apache.org/docs/format/Columnar.html),
so batches cross the C Data Interface without copying.

## Buffers

`Buffer<T>` owns a contiguous run of fixed-width values. It is immutable once built.
`Buffer.slice(offset, len)` returns a view (`[T]`) into the same memory and never allocates.
Worker threads share buffers by borrowing them inside a scoped `fork`; there is no reference counting.

Storage is a `Vec<T>`, which Blood aligns to at least 16 bytes. Arrow requires 8 and recommends 64;
64-byte alignment is tracked in [#171](https://github.com/frivol-io/plasma/issues/171).

## Validity bitmaps

A validity bitmap has one bit per value, least significant bit first: value `i` is valid when bit
`i % 8` of byte `i / 8` is set.

- `BitmapBuilder` appends bits and fills whole bytes at a time with `push_n`.
- `BitmapView` is a bitmap plus a bit offset and length, so slicing is free and offsets need not be
  multiples of 8.
- `count_set`, `and` and `or` read 64 bits at a time from any offset and write a bitmap that starts
  at offset 0.

## Primitive and Boolean arrays

`PrimitiveArray<T>` pairs a `DataType` with a `Buffer<T>` and an optional validity bitmap. The value
type `T` sets the width: integers, floats, the temporal types (`Date32` and `Time32` use `i32`;
`Date64`, `Time64`, `Timestamp` and `Duration` use `i64`) and `Decimal128`, which uses `Int128`
(16 bytes, little endian) because Blood has no 128-bit integer yet
([anomalyco/blood#9092](https://github.com/anomalyco/blood/issues/9092)).
Null slots hold zero. `BooleanArray` packs values into a bitmap, one bit each.

Build arrays with `PrimitiveBuilder` or `BooleanBuilder`. An array without nulls has no validity
bitmap, and slicing an array returns a view without copying.

## String and binary arrays

`VarBinaryArray<O>` is the offset layout: `Utf8` and `Binary` use `i32` offsets, `LargeUtf8` and
`LargeBinary` use `i64`. Value `i` is `data[offsets[i]..offsets[i + 1]]`.

`ViewArray` is the view layout (`Utf8View`, `BinaryView`). Each value has a 16-byte view: a `u32`
length, then either the bytes themselves when they fit in 12 bytes, or a 4-byte prefix, a buffer
index and an offset into one of the data buffers. The builder starts a new data buffer every 16 MiB.

UTF-8 types validate every value when the array is built. `to_view` and `to_offsets` convert
between the two layouts.

## Schemas and record batches

`Array` wraps any array, one variant per physical layout (`I32` also holds `Date32` and `Time32`;
`Offsets32` holds `Utf8` and `Binary`). `Array.data_type()` gives the logical type.

A `Schema` is a list of `Field`s (name, type, nullability, metadata). `RecordBatch.new` checks that
there is one column per field, that all columns have the same length, that each column's type
matches its field, and that non-nullable columns have no nulls. `RecordBatch.project` moves the
chosen columns into a new batch without copying them.
