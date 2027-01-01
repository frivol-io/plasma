# Format readers

A file becomes a table in two steps: registering it keeps only metadata in memory, and each scan
reads and decodes what it needs, per morsel, on all workers. This page maps the readers and how they
plug into scans. The user-facing pages under [File formats](../formats/index.md) describe the formats;
[execution](execution.md#scans-of-parquet-files) describes the scans that drive the readers.

## From file to table to scan

- `Tables.add_file(name, path)` and `file_table` (`pkg/exec/operators/file_scan.blood`) detect the
  format from the path (`FileKind::of_path`) and read the schema: for Parquet, the footer plus the tail
  — page indexes and Bloom filters — with no data decoded; for CSV, inferred from the first rows,
  and the file is cut into chunks of about 1 MiB that end where a row ends, so only the chunk bounds
  stay in memory ([reading in chunks](../formats/csv.md#reading-in-chunks)).
- A `Source::Scan` in a pipeline reads the planned columns of a registered table and casts each one to
  the type the plan gives it (`scan.blood`). File scans cut the file into units: one row group per
  unit for a Parquet file with at least two row groups per worker, up to eight chunks per unit for
  CSV. The driver reads the bytes of the next units from disk before each round; the workers decode
  them and push the batches through the pipeline
  ([scans of Parquet files](execution.md#scans-of-parquet-files),
  [scans of CSV files](execution.md#scans-of-csv-files)).
- `parquet_scan.blood`, `csv_scan.blood` and `json_scan.blood` implement the per-format units.
  `execute_with_counts` also returns each Parquet scan's `ScanCounts`: how many row groups and pages
  were read and skipped, and how many values were decoded.

## Skipping what the query does not need

- `condition_for` (`scan_condition.blood`) turns the scan's filter into a condition for the Parquet
  reader ([skipping data](../formats/parquet.md#skipping-data),
  [filters as Parquet conditions](execution.md#filters-as-parquet-conditions)): comparisons of a column
  with a literal, `BETWEEN`, `IN`, `IS NULL`, boolean columns, and `AND` / `OR` / `NOT` of those. A cast
  around the column is ignored if it keeps every value; a part that cannot be translated is left out
  of an `AND`, but makes a whole `OR` untranslatable. The filter still runs above the scan, so the
  result does not depend on what was skipped.
- Row groups whose statistics rule out the condition are not read at all
  ([parts of a file](../formats/parquet.md#parts-of-a-file)); `filter_rows` drops the rows that fail
  the single-column parts and decodes the scan's other columns only for the kept rows
  ([filtering rows](../formats/parquet.md#filtering-rows)). An aggregate without groups over a
  column-less scan goes further: the [optimizer](optimizer.md#answering-aggregates-from-statistics)
  answers `min`, `max` and `count` from the footer's row-group statistics and reads no page at all.
- Delta Lake and Iceberg tables are registered by the C API (`plasma.capi`): they open the snapshot,
  prune its files with the filters the optimized plan hands the scan, read the files that are left one
  per morsel on all workers and register their rows with `Tables.add`, so the scan itself then runs
  like any in-memory table ([running pipelines](execution.md#running-pipelines);
  [Delta Lake](../formats/delta.md#skipping-files), [Iceberg](../formats/iceberg.md#skipping-files)).

## The readers themselves

| Format | Package | Key files | User page |
|---|---|---|---|
| Parquet | `pkg/formats/parquet` | `reader.blood`, `page.blood`, `metadata.blood` (Thrift compact protocol from `pkg/libs/thrift`), `skip.blood`, `condition.blood`, `statistics.blood`, `page_index.blood`, `bloom.blood`, `writer.blood` | [Parquet](../formats/parquet.md) |
| CSV | `pkg/formats/csv` | `scan.blood` (byte-level row and field scanning), `parse.blood`, `column.blood`, `infer.blood`, `chunks.blood`, `reader.blood`, `writer.blood` | [CSV](../formats/csv.md) |
| JSON / NDJSON | `pkg/formats/json` | `chunks.blood`, `parse.blood`, `reader.blood`, `write.blood` | [JSON](../formats/json.md) |
| Delta Lake | `pkg/formats/delta` | `log.blood`, `snapshot.blood`, `pruning.blood`, `statistics.blood`, `rows.blood` (deletion vectors), checkpoint reading and writing | [Delta Lake](../formats/delta.md) |
| Apache Iceberg | `pkg/formats/iceberg` | `rest.blood` (REST catalog), `manifest.blood` and `manifest_list.blood` (Avro from `pkg/libs/avro`), `pruning.blood`, `read.blood`, deletes | [Iceberg](../formats/iceberg.md) |
| Storage | `pkg/libs/objstore` | local files, S3, GCS, Azure Blob/ADLS and HTTP(S); **not for production** until Blood's TLS is audited or replaced ([design](design.md#remote-storage-and-tls)) | [Storage](../formats/storage.md) |

Plasma owns its Parquet and CSV readers rather than building on Blood's first-party packages; the
reasons are in [the design notes](design.md#arrow-compatible-columnar-core). Readers are fuzzed with
damaged input: [Fuzzing](fuzzing.md).

### Decoding Parquet pages

- Bit-packed runs, which hold dictionary codes and levels, unpack 32 values at a time: 32 values of `w` bits
  fill exactly `4w` bytes, and `unpack32` (`hybrid.blood`) has one copy of the loop per width from 1 to 32, so
  the shifts are constants. Inside a block, one load of 8 bytes serves the `64 / w` values that do not cross
  its end, so a wide code is read with a fraction of the loads. Values go into a buffer the reader keeps
  across pages; when the reader collects codes, the runs are unpacked straight into the key buffer, without
  a detour through a scratch slice. A run that starts in the middle of a byte, and the last few values of a
  page, take the one-value-at-a-time path. Codes are checked against the size of the dictionary once per
  page, so a corrupt code is an error and never an index out of bounds.
- A PLAIN page of INT32, INT64, FLOAT or DOUBLE values gets room for all its values at once, and they are
  written in place. Blood has no copy of little-endian bytes into a typed buffer, so this loop is the
  closest to a single copy; INT96 and FIXED_LEN_BYTE_ARRAY pages are one byte copy.
- With `string_views`, the strings of a dictionary become a `DictionaryViews` (`views.blood`) the first time a
  batch needs them: one 16-byte view per value, the values longer than 12 bytes back to back in one buffer,
  and the values that are not valid UTF-8 marked, so only rows that use those fail. A data page then appends
  one view per code. Array buffers are owned vectors rather than shared ones, so a batch either copies the
  dictionary's long strings whole into its buffer 0, when they are at most twice the long strings its rows
  use, or copies only the long strings of its rows into buffer 1, where plain pages put theirs too.
  `ViewArray.new_unchecked` builds the array without checking the views and the text again.
- With `filter_rows`, a filter column keeps the dictionary codes of its rows whatever its type
  (`read_checked`, `dictionary_filter.blood`). If every row of the batch has a code, the checks run once on
  the dictionary values, made into an array once per column chunk, and the result is kept on the cursor; a
  row then meets the checks if its code does, and a null row if a null would. Dictionary values that do not
  make an array, such as strings that are not UTF-8, send the batch down the usual path, so only rows that
  use them fail.
- The rows a filter keeps are a bitmap, never a list of booleans: codes map through the per-dictionary
  verdict table one 64-bit word at a time (`coded_rows`), the kept runs of a bitmap become row ranges
  without looking at a single row (`narrow`), and the checks of several parts of a condition join a byte
  at a time, which is eight rows at once. A page whose values are not dictionary-coded is checked where
  they lie too: `values_meeting` (`late.blood`) compares the decoded values in place — integers against an
  i64 bound, floats with NaN larger than every other float, strings by their bytes — so a filter column
  the read does not select never becomes an array at all. Only a key filter, a 96-bit timestamp, a
  fixed-length byte array, or a key that does not fit in an i64 makes the reader fall back to building the
  array and checking it row by row.

## Tests

Unit tests sit next to the code in each package (`*_tests.blood`, plus fuzz tests); format round-trips
and EXPLAIN output are golden files in `tests/golden`, SQL-level reads run in `tests/sqllogictest`,
and Delta tables are checked against the Delta Acceptance Testing fixtures in `tests/delta/`.
