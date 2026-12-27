# Interop

Arrays and record batches cross the C API as the
[Arrow C Data Interface](https://arrow.apache.org/docs/format/CDataInterface.html), so pyarrow,
pandas and other Arrow tools can read them. `pkg/bindings/capi/cdata.blood` implements it.

## Exporting

`export_array` and `export_batch` copy a Blood array into buffers allocated with `malloc`, then fill
an `ArrowArray` struct that the caller provides. `export_field` and `export_batch_schema` do the same
for `ArrowSchema`. A record batch becomes a struct array (format `+s`) with one child per column.
Arrays are always exported with offset 0, and the validity buffer is left out when there are no nulls.

The release callbacks are `plasma_arrow_release_array` and `plasma_arrow_release_schema`, exported by
`libplasma`. They free every buffer, child and string, then mark the struct released. Blood can't take
the address of its own functions, so the caller passes both addresses in.

## Importing

`import_array` and `import_batch` read an `ArrowArray` and `ArrowSchema` that another library filled,
honour their offsets (so sliced arrays work), and copy the data into Blood arrays. The caller keeps
ownership and calls the producer's release callbacks afterwards.

## Supported types

Booleans, signed and unsigned integers, floats, dates, times, timestamps (with or without a time
zone), durations, strings and binary in all three layouts (`u`/`z`, `U`/`Z` and the `vu`/`vz` views),
and record batches. Decimal128, nested types and dictionaries raise an error that names the format.

## Limits

Data is copied in both directions, because Blood can't yet hand its own memory to C
([#179](https://github.com/frivol-io/plasma/issues/179), anomalyco/blood#9104). Every C API call is
self-contained, because a Blood library can't keep values between calls
([#222](https://github.com/frivol-io/plasma/issues/222), anomalyco/blood#9228). For the same reason
there is no `ArrowArrayStream` yet: a stream needs state that lives across `get_next` calls.

`plasma_arrow_roundtrip` imports a value and exports it again. The pytest suite uses it to check
every type against pyarrow, and to check that repeated round trips don't leak.
