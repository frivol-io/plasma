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
- `count_set`, `and`, `or` and `word` read 64 bits at a time from any offset and write a bitmap that
  starts at offset 0. The kernels' SQL `AND`, `OR`, `NOT`, `IS NULL` and `IS NOT NULL` use them to
  combine the value and validity bitmaps of 64 rows with a few bitwise operations.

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
between the two layouts. `slice_to_view` turns a range of an offsets array into views.
`ViewArray.slice` and `ViewArray.take` copy a range or a list of views: a short value moves with its
16-byte view, and a long one is also copied into a new data buffer. All three skip validation,
because their source is already valid, and copy each value once.

## Nested arrays

`ListArray<O>` holds `List` (`i32` offsets), `LargeList` (`i64`) and `Map` (`i32`). List `i` is
`values[offsets[i]..offsets[i + 1]]`, where `values` is one child `Array` of the item type, so lists
nest by making the child another list. A `Map` is a list of non-null-keyed `Struct` entries with a
key and a value field. `FixedSizeListArray` has no offsets: list `i` is `values[i * n..(i + 1) * n]`.
`StructArray` has one child `Array` per field, each as long as the struct, plus its own validity.

`DataType.list`, `large_list`, `fixed_size_list` and `map` build the types with Arrow's default
field names (`item`, `entries`, `key`, `value`). `new` checks that the children's types match the
fields, that offsets start inside the values and never decrease, that child lengths fit, and that
map keys are not null. Values under a null list or struct are not checked.

`take`, `filter` and `slice` in `plasma.kernels` handle nested arrays by taking the matching child
rows, so a slice of a list array copies only the values its lists use.

## Dictionary arrays

`DictionaryArray` holds a `Dictionary(key, value)` column as two arrays: `keys`, one integer per
row of any signed or unsigned width, and `values`, each distinct value once. Row `i` is
`values[keys[i]]`, and a null key is a null row. `new` checks that the keys are integers and that
every non-null key is non-negative and inside `values`; the key under a null row is not checked.

`encode_dictionary(array, key_type)` in `plasma.kernels` finds the distinct non-null values with a
`GroupTable`, in first-seen order, and fails when the key type is too narrow for their count.
`decode_dictionary` gathers `values` by key with `take_nullable`, so null keys never index into the
values. Batches encoded apart have different values for the same key, so
`unify_dictionaries` builds one set of values for all of them and remaps each batch's keys into it.
`decode_batch` decodes every dictionary column of a batch and sets its fields to the value types.

A schema field may name the plain type of a column that arrives as a dictionary of it: the Parquet
reader keeps a dictionary-encoded string column as `Dictionary(UInt32, Utf8)` under a `Utf8` field
when every page of the batch is dictionary-encoded and there are at least four rows per value, so
filters compare the codes instead of the strings. `RecordBatch` accepts that, and the scan hands
the dictionary to the pipeline; kernels that do not read codes (`GroupTable`, joins, sort keys,
writers, the C API) decode it first.

## Schemas and record batches

`Array` wraps any array, one variant per physical layout (`I32` also holds `Date32` and `Time32`;
`Offsets32` holds `Utf8` and `Binary`). `Array.data_type()` gives the logical type.

A `Schema` is a list of `Field`s (name, type, nullability, metadata). `RecordBatch.new` checks that
there is one column per field, that all columns have the same length, that each column's type
matches its field (a dictionary column may stand in for a field of its value type), and that
non-nullable columns have no nulls. `RecordBatch.with_rows` also takes the
number of rows, so a batch without columns can still have rows. `RecordBatch.project` moves the
chosen columns into a new batch without copying them.

## Borrowed views of arrays

`Array.views_of` returns an `ArrayView`: the array as a borrowed tree of buffer slices in Arrow
buffer order (validity bitmap first, then the data buffers, then the children), and
`RecordBatch.views_of` returns a `BatchView` of its columns. Every slice has the layout the Arrow C
Data Interface expects, so a caller can hand the buffer addresses to C and share the memory instead
of copying it; `BufferView` keeps the element type of each slice so its address can be taken.

## Spilling batches

`spill_batch` appends the buffers of a batch to bytes: the row count, then for each array its buffers in
field order, each as a length and its little-endian values, and its bitmaps as a bit count, a byte count
and the bytes. `read_spilled` takes a batch back given its schema, which decides which array each column
becomes. Reading checks every length against the bytes left and fails with `InvalidArray` on a cut-off
file. `plasma.memory.SpillFile` writes these to temporary files.
