# Compute kernels

`pkg/core/kernels` holds vectorized functions over whole arrays.

## Arithmetic

`arith(op, a, b, type)` applies `+`, `-`, `*`, `/` or `%` to two arrays of the same length;
`arith_scalar` and `scalar_arith` take a constant on the right or the left. They work on every
integer and float type through the `Numeric` trait. Decimals have their own functions, below.

They follow SQL rules:

- A null in either input gives a null. Rows that are null are never computed, so a zero divisor in
  a null row is not an error.
- Integer overflow raises `ArithmeticError` naming the type and operator, for example
  ``Int64 out of range in `+` ``. Float operations raise when a finite input gives an infinite result.
- Division or remainder by zero raises `division by zero`.
- `%` keeps the sign of the dividend (`-7 % 3` is `-1`).

`+` and `-` on every type, and `*` and `/` on floats, first run a loop without branches: it computes
every row, null or not, and ORs an overflow flag per row (the sign bit of `(a ^ r) & (b ^ r)` for
signed integers, the carry for unsigned ones, and an infinite or NaN result for floats). Such a loop
compiles to vector instructions. Only when the flag is set does the kernel run again row by row,
skipping null rows, to find out whether the overflow was real and which error to raise. Integer `*`,
`/` and `%` always take the row-by-row path.

The row-by-row loops decide once per batch whether an input has nulls: a validity bitmap counts only
when a bit in it is unset. Without nulls the loop reads the value slices and tests no validity.
With nulls it reads the bitmap one 64-row word at a time to find each run of valid rows, skipping
nulls with `trailing_zeros`, and loops over the run with no test per row. The decimal kernels below
loop the same way.

`decimal_arith`, `decimal_arith_scalar` and `scalar_decimal_arith` do the same for Decimal128. They
take the `DecimalType` of each operand and get the result type from `plasma.types.decimal_result`,
the function the planner uses, so the two cannot disagree ([rules](../sql/data-types.md#decimal)).
The operands may have different scales. Results are exact; only `/` rounds, half away from zero, to
the declared scale. Intermediate values use up to 256 bits, and a result with more digits than its
type holds is an error.

`+`, `-` and `*` work in blocks of 1024 rows. A first loop computes each row of the block from the
low 64 bits of its operands into a 128-bit result, which cannot overflow, with no branch per row:
the sum or difference of two i64, or their product, and for operands of different scales the
products with `10^k` (`k` up to 18) first. It ORs into one word `hi ^ (lo >> 63)` of each operand,
which is zero only when the operand fits an i64, and a bit set when the result's magnitude reaches
`10^precision`. When the word is zero the block is done. Otherwise that block and the rest of the
batch are computed on the 128-bit path, which skips null rows and raises the error if there is one,
so a batch with wide values computes at most one block twice. A constant operand is written out
once per call as a block of copies, so the loop reads both operands the same way. Rows that are
null are set to zero afterwards. `/` and `%` always take the 128-bit path, where operands that fit
in 64 bits still take a shorter path.

`decimal_negate` and `decimal_abs` are unary minus and `abs` for decimals. The result has the type of the
operand, and both signs hold the same digits, so a valid decimal never overflows.

## Comparison and logic

`compare` and `compare_scalar` evaluate `=`, `<>`, `<`, `<=`, `>`, `>=`, `IS DISTINCT FROM` and
`IS NOT DISTINCT FROM` on primitive arrays; `compare_utf8` and `compare_views` (with `_scalar`
variants) do the same for strings, byte by byte. A null on either side gives null, except for the
`DISTINCT` forms, which treat two nulls as equal. Floats follow PostgreSQL: `NaN` equals `NaN` and
sorts above every other value.

`compare_views_scalar` with `=` or `<>` builds a `ViewKey` from the constant once. Each row then
compares the first 8 bytes of its view (the length and up to 4 bytes), and the next 8 for a value of
at most 12 bytes. Only a longer value with the same length and first bytes reads its data buffer.

`compare_decimals` and `compare_decimals_scalar` take the `DecimalType` of each side and compare the
numbers. Different scales are brought together in 256 bits, so the answer is exact even when no
`decimal(38, s)` holds both sides. The planner casts both sides to one decimal type before it compares,
so a plan can still fail on a value that does not fit that type.

`and`, `or` and `not` use three-valued logic: `false AND NULL` is `false`, `true OR NULL` is `true`,
and every other combination with a null is null. `is_null` and `is_not_null` never return null.

The six ordinary comparisons on primitive arrays write their result eight rows at a time into
bytes, with no per-row branches or builder calls, and take the validity from the inputs as a whole.

## Dates

`extract` takes a `DatetimeField` from a `Date32` or timestamp column and returns the unscaled values of a
decimal. `plasma.types.extracted_type` gives its type, which holds the field of every value the input type can
have, so `extract` never fails on a value. The rules are in the [SQL reference](../sql/date-functions.md).

`to_zone_clock` and `from_zone_clock` run `AT TIME ZONE`. They find the offset of each row by binary search in
a `plasma.types.ZoneRules`: the changes of a zone's clock until 2500, after which they repeat every 400 years.

Kernels do not read files, so the C API package finds the changes. Before it optimizes a plan, it loads each
zone of `Plan.zone_names` with Blood's `time` package and sets the changes on the calls of `timezone` with
`Plan.with_zones`. A zone takes up to 10 ms per query. `EXPLAIN` and the JSON of a plan show only its name, so a
plan read from JSON needs `with_zones` again.

## Strings

`length`, `lower`, `upper`, `position`, `substring`, `trim_chars`, `concat` and `like` work on `Utf8`,
`LargeUtf8` and `Utf8View` columns; both arguments may have different layouts. `position_scalar`,
`substring_scalar`, `trim_chars_scalar` and `like_scalar` take a constant. The rules are in the
[SQL reference](../sql/string-functions.md).

- A string result has the type of the first argument, so a plan does not get a cast it did not ask for.
  `concat` has no first argument in that sense and takes the result type. `Utf8` results over 2 GiB are an
  error. `length` and `position` return `Int32`, like PostgreSQL.
- Bad arguments raise `StringError`. Rows that are null are never computed, so they raise nothing.
- Results are written to one buffer for the whole column, so no row allocates. A `Utf8View` result is
  copied from that buffer once more; it does not share the buffers of its input.
- `concat` takes a list of columns and constants. `ConcatNulls.Propagate` is `||` and `ConcatNulls.Skip`
  is `concat()`.
- Counting and skipping characters looks at 8 bytes at a time. `lower` and `upper` change runs of ASCII
  8 bytes at a time and decode only the other characters.

`LikePattern.new` splits a pattern into literals and the wildcards between them. Patterns such as `abc`,
`abc%`, `%abc` and `%abc%` become one comparison or search. For the others, each part between two `%` is
searched once, from left to right, and taken at its first match: a later match could only leave less text
for the rest. So `%a%a%a%b` reads the text once. A part with `_` between literals, such as `%a_a_b%`, can
take time proportional to the length of the text times the length of that part.

`like` takes a column of patterns and splits a pattern again only when it differs from the one in the
previous row.

## Filter and take

`SelectionVector.from_mask` turns a boolean mask into the row numbers to keep; a null in the mask
drops the row, as in `WHERE`. It ANDs the mask with its validity, then walks 64 bits at a time,
skipping empty words and taking set bits with `trailing_zeros`. Operators can pass a selection vector along and copy rows only when a
later step needs contiguous data. `take` copies the chosen rows of any `Array` (rows may repeat or
come in any order), `filter` is `take` of a mask's selection, `slice` is `take` of a range, and
`take_batch` / `filter_batch` do the same for every column of a `RecordBatch`. `concat_batches` appends batches with the same columns into one. Nested arrays take the
child rows their lists or structs use, recursively.

`take_nullable(array, rows, valid)` is `take` where row `i` of the result is null when `valid` is
unset there. It does not read those rows, so they may hold any number; decoding a dictionary uses
it for null keys, and joins can use it for rows without a match. A dictionary array takes only its
keys and keeps its values.

A gather of a primitive array decides once whether `valid` and the source have nulls. Without
either, it copies the values and the result has no validity bitmap. With them, it copies the runs
of rows `valid` keeps, found a 64-row word at a time, and builds the result's validity one word at a
time.

## Hashing

`hash_column` hashes one column into a `Vec<u64>`, one hash per row; calling it again for another
column combines the hashes, so `hash_batch` hashes several key columns at once. Values that SQL
treats as equal hash the same:

- strings hash their bytes, so offset and view layouts agree;
- signed integers hash the same at every width (`-5i32` and `-5i64`);
- `-0.0` and `0.0` match, and so does every `NaN`;
- every null hashes to `NULL_HASH`, so nulls group together;
- a dictionary hashes like its decoded values.

Decimals hash their digits without the scale. `1.5` and `1.50` hash the same only after a cast to one
type, which the planner adds to comparisons and join keys.

## Casts

`cast(array, type)` converts an `Array` to another type and raises `CastError` when a value doesn't
fit. `try_cast` returns null for those values instead. Both still raise for pairs of types that
can't convert at all, such as `Float64` to `Boolean`. The SQL rules are in the
[CAST reference](../sql/cast.md).

Numbers pass through the `CastNative` trait. Every value widens to an `i64`, `u64` or `f64`, then
narrows to the target with a range check, so each type needs only one conversion each way.
Decimals have their own path with exact 128 and 256-bit arithmetic. Strings, dates and timestamps convert
through their text form. Dates and timestamps are held as
seconds plus nanoseconds, which keeps every Arrow time unit exact.

## Grouping

`GroupTable` gives each distinct key a dense group id, starting at 0. Hash aggregate and hash join
build on it. `insert(keys, ids)` takes one or more key columns of a batch and writes one group id
per row, adding new keys as it meets them. Keys follow SQL grouping: nulls form one group, `NaN`
matches `NaN`, and `0.0` matches `-0.0`.

Each row's key is encoded into bytes: a validity byte, then 8 canonical bytes for numbers, booleans
and dates, 16 for decimals, or a length and the bytes for strings. All batches must have the type the
table was made for, so decimal keys always share one scale. When no key is a string, every encoding
has the same width: a batch is encoded at fixed strides, and the table finds group `g`'s key at
`g` times that width without reading where it starts.

`GroupTable.with_ranges(types, ranges)` packs keys into 8 bytes when they fit in 64 bits together. Each integer
or date key gets as many bits as the distance between its smallest and largest value needs, and one bit
that says it is null. Keys of 8, 16 or 32 bits have their type's range; other ranges come from statistics:
the physical planner (`plan_pipelines_with`) passes the ranges that the optimizer's estimates give for group
keys that are plain columns, widened by 1 for rounding. Statistics can be old, so a key with a value outside
its range keeps the encoding above instead. That encoding is 9 bytes per key, never 8, so the two can't be
mixed up, and equal keys always encode the same way. A table that meets such a key switches to reading
where each key starts. All tables of one aggregate get the same ranges, because they merge, scatter and
spill each other's keys; `merge` refuses tables with other ranges. Joins don't pack their keys; a join on
one integer key takes the path described under hash join instead.

`insert` works on blocks of 256 rows. It hashes every key of the block first, then grows the slots once
so that the whole block fits with the table at most half full, then finds or adds each key. The lookups
don't wait on a hash, and the table doesn't move under them. Each shape of key has its own path:

- One integer, date or float key: the hash and the comparison read the key's bits from the column, and
  nothing is encoded. A new group stores the same 9 bytes as the general encoding, and the hash is the
  one those bytes give, so these groups merge, scatter and spill like any other.
- One packed key: the same, with its 8-byte word.
- One string key: each row is appended to the encoded keys whole.
- Several keys: the general encoding above.
- Dictionary-coded keys: when every key column is dictionary-coded, as Parquet string columns are
  scanned, and the product of the dictionary sizes (each plus one for null) is at most 2^16, the
  row's combined code `c1 * (|d2| + 1) + c2` indexes an array that holds the group of each code met
  in the batch. Only the codes met for the first time are decoded and looked up in the table, so
  dictionaries that change between batches still agree on the groups. TPC-H Q1 groups by two such
  columns. Otherwise the dictionaries are decoded first. The aggregate passes a dictionary column of
  the key's type to the table as it is.

A table from `with_ranges` whose only key is one word (one integer, date or float key, or one packed
key) picks how a key finds its group from the data, and only ever moves towards hashing:

- **Keys that ascend.** As long as every key of a batch is at least as large as the one before it, and
  the first at least as large as the table's last group, a key opens a group when it differs from the
  one before it. Nothing is hashed or looked up. Rows sorted by an order number or written over time
  come this way. A batch with a null or a key out of order ends it.
- **Keys close together.** If the keys of the first batch, and the groups there are, lie within 65,536
  of each other, each key finds its group in an array at its distance from the least key, with some
  room on both sides. A key outside the array turns the table over to hashing for the rest.
- **Few groups.** While a hashed table has at most 512 groups, a key is compared with the group last
  seen at its place in an array of 4,096 before the slots are asked; that needs a cheaper hash and no
  probe. It stops for good once more than 512 + n/8 keys of a batch miss.

Groups opened these ways store the same bytes and hashes as hashed ones, and stay in first-seen order,
so they merge, scatter and spill like any other. The slots know nothing of them until the table goes
over to hashing, which puts all groups there; `merge`, `merge_groups` and `insert_rows` always do.
`reach()` gives the least and greatest key of such a table without a null key, and their groups, in the
order of the key type.

`GroupTable.with_slots(types, ranges)` makes a table whose only key is an integer with a range, which has
a group for every number of the range and then one for null from the start, so that a key's group is its
distance from the least number in every such table. `slots()` says how many groups those are, and
`hit_groups(from, to)` which of them rows have; `partition_groups` leaves out the others. A key outside of
the range goes the general way and gets a group behind the slots. `keys_in(from, to)` decodes the keys of
a range of groups.

An encoding of 8 to 16 bytes, such as one or two
fixed-width keys, hashes from two 8-byte loads without a call. The table hashes and compares these encodings in
an open-addressing table that doubles when it is half full. Each slot keeps the top 31 bits of its
key's hash next to the group id, so a probe passes the slots of other keys without loading them. A warm table reuses its buffers, so
inserting a batch doesn't allocate. `keys()` decodes the groups back into columns of the original
types. `merge(other, ids)` adds another table's groups, so each worker of the morsel scheduler can
build its own table and the results are merged at the end. `partition_groups(partitions)` lists a
table's groups by the partition their hash falls in, in one pass. `merge_groups(other, groups, ids)`
then adds only the listed groups of another table, so merging partition `p` costs only the groups in
`p`. Partitions use the high 32 bits of the hash, and the table's slots use the low bits.
`scatter(keys, parts, rows)` encodes and hashes a batch's keys without adding groups. It appends each
key to the `KeyRows` of its partition and its row number to that partition's row list.
`insert_rows(keys, ids)` adds `KeyRows` to a table without encoding or hashing them again.

## Hash join

A hash join indexes its build side in three steps, each of which runs on all workers.

1. **Collect.** Each worker has a `JoinBuilder` (`join.blood`). `JoinBuilder.new(types, nulls_equal, rows)`
   takes one flag per key: a row with a null in a key whose flag is false is left out, because `=` never matches
   null; a key with the flag set treats null as a value, as `IS NOT DISTINCT FROM` does. `insert(keys,
   first_row)` adds one batch and numbers its rows from `first_row`. Integer and date keys that match no null
   are kept as 64-bit words with the sign bit flipped, so that unsigned comparison orders them, and the builder
   keeps the smallest and largest word of each key. One string key that matches no null is kept as its own
   bytes; any other keys as the encoded row.
2. **Lay out.** `JoinLayout.of(builders)` looks at the ranges of all builders and picks how a key finds its
   place:

   | Keys | Placing | Place of a key |
   |---|---|---|
   | Integer keys whose range is less than `max(8 × keys, 65536)` wide | direct | its distance from the smallest key, no hash |
   | One integer key, or several whose ranges multiply to less than 2^63 | hashed word | a hash of the word; several keys first become one word, `((k1 - low1) × span2 + (k2 - low2)) × …` |
   | Several integer keys that do not fit one word | packed | a hash of their words as bytes |
   | Strings and encoded rows | bytes | a hash of the bytes |

   Several keys that fit one word and whose combined range is narrow enough are direct too. The index is cut
   into shards, up to 1024, so that each shard holds about 32768 keys: by the top bits of the place for a
   direct index, by the top bits of the hash otherwise. Each builder then deals its keys to the shards
   (`deal`).
3. **Build.** `JoinShard.build(layout, builders, deals, p)` builds shard `p` from the keys of every builder
   that went to it. A direct shard is an array of heads indexed by place. A hashed shard is an
   open-addressing table at least twice the size of its rows, whose slot comes from the hash bits below the
   shard bits. When no key of a shard repeats, a head holds the build row itself; otherwise it holds the
   key's number, and the rows of each key are stored next to each other (`starts`, `list`).
   `JoinIndex.new(builders, layout, shards)` puts the shards together; `JoinIndex.build(builders)` does all
   three steps on one thread.

`seek(keys, matches)` works on blocks of 256 probe rows. It finds each key's shard and head first and writes
a hit or a miss per row, so the lookups of one block overlap instead of each waiting for the one before. The
probe side must have the same key types as the build side, and a null key finds nothing. Then:

- `pairs(matches)` writes one `(probe row, build row)` pair per match to `JoinMatches.probe_rows` and
  `build_rows`, in probe order. When every build key is unique it does this without a branch per row.
- `outer(matches)` does the same, and gives a probe row without a match one pair with `NO_ROW` as its build
  row, for outer joins.
- `found_rows(found)` lists the probe rows that have (or have not) a match, for semi and anti joins.
- `most_found(matches)` is the most build rows any probe row found, which a `Single` join checks.

`JoinMatches` is reused across batches, so each probe worker keeps its own and a warm probe does not allocate.
`spill_partitions(keys, parts, level)` gives the spill partition of each key row from the hash of its encoded
row.

A built index also sums up each integer or date key for the scan of the probe side (`join_filter.blood`).
`filter_plan(k)` decides what the `KeyFilter` of key `k` holds:

- always the range of the key;
- for a single key, a bitset over the range when the range is under 2^26 values and the bitset takes no more
  bytes than `max(Bloom filter, 1 MiB)`; no bitset when the keys fill the whole range;
- otherwise, for a single hashed key, a split-block Bloom filter of 8 bits per distinct key, from 64 KiB to
  32 MiB, as Parquet defines it. Its blocks are cut along the shards, so the worker that fills a shard's part
  needs no lock.

`fill_filter(plan, piece, words)` fills one piece of the filter: a direct index reads the bitset off its
heads, a hashed one marks its keys. `KeyFilter.of_plan(plan, words)` wraps the result, and `key_filter(k)` does
it all on one thread. `holds(x)` is true for every key, so a row it rejects has no match; a Bloom filter also
lets through a few values that are no key. `rows(array)` tests a whole column of an integer type and rejects
its nulls. `KeyFilter.of(column)` builds an index of one column only to get its filter.

## Aggregate functions

An `Accumulator` computes one aggregate for every group. `update(groups, group_count, values)`
takes a batch's group ids from `GroupTable` and the input column; `finish(group_count)` returns one
value per group. An aggregate without `GROUP BY` uses one group. `COUNT(*)` uses `update_rows`,
because it reads no column.

| Function | Input | Result |
|---|---|---|
| `COUNT(*)`, `COUNT`, `COUNT(DISTINCT)` | any type | `Int64`; `0` for a group with no rows |
| `SUM` | numbers | `Int64` for signed integers, `UInt64` for unsigned, `Float64` for floats, `Decimal128(38, s)` for decimals |
| `AVG` | numbers | `Float64`; `Decimal128(38, max(s, 6))` for decimals of scale `s` |
| `MIN`, `MAX` | numbers, dates, times, strings, binary | the input type |

These follow PostgreSQL: nulls are skipped, and `SUM`, `AVG`, `MIN` and `MAX` of a group with no
non-null values are null. A `SUM` of only `-0.0` is `-0.0`, but the `AVG` is `0.0`. Integer `SUM` overflow raises an error. `NaN` is the largest float.
Strings compare byte by byte. Two choices differ from PostgreSQL, which uses exact `numeric`
results: integer `AVG` is a `Float64`, and `SUM` of `Int64` raises on overflow.
`COUNT(DISTINCT)` keeps a `GroupTable` of (group, value) pairs.

A decimal sum is one i128 per group, added without a check per row: an addition that overflows leaves
i128::MIN, which lies outside every decimal type and which every later addition keeps. The overflow is
reported when the sums finish, with the same out-of-range error as a final sum that doesn't fit 38 digits.
So a sum may leave 38 digits on the way and come back, but not 128 bits. `AVG` divides the exact sum by
the count and rounds once, half away from zero, so it can succeed where `SUM` of the same rows is an
error, as long as the sum fits 128 bits. A merge adds the sums and keeps an overflow.

`update` runs one loop per aggregate and kind of state (signed, unsigned, float, decimal) over the
group ids, chosen once per batch, with a variant for columns without nulls; counts have a loop of
their own. Minimums and maximums start at the value that loses every comparison, so a row needs no
check whether its group has a value yet: the count says whether it has. Integer sums wrap and collect
the overflows without a branch, then fail once for the batch. The rows of a batch reach the states in
one of three layouts:

- Up to 32 groups: each group's state is spread over the lanes of 64 slots. Lane `l` of group `g` is
  slot `g + l * stride`, with `stride` the number of groups rounded up to a power of two, and row `r`
  goes to the lane at `(r * stride) % 64`. Consecutive rows of one group then don't wait on each
  other's stores. The lanes are added into the groups at the end of the batch.
- One group, or long runs: when the rows of one group mostly follow each other (fewer runs than an
  eighth of the rows, judged from the first 256 rows and then all of them), each run is reduced into
  a local value and added to its group once.
- Otherwise each row updates its group's state.

`merge(other, ids, group_count)` folds another worker's accumulator into this one, using the ids
from `GroupTable.merge`, and skips groups that are `NOT_IN_PARTITION`. `merge_groups(other, groups,
ids, group_count)` folds only the listed groups, using the ids from `GroupTable.merge_groups`. Counts
and sums add, minimums and maximums compare, and `COUNT(DISTINCT)` inserts the other worker's
(group, value) pairs, so a value counted by two workers counts once. Float sums can differ in the
last bits between 1 and N workers, or between layouts, because the additions happen in a different order.

`SUM`, `MIN` and `MAX` of an `Int64` column without nulls into a single group (an aggregate
without `GROUP BY`) skip the per-row work. `SUM` adds the high and low 32 bits of each value in two
separate totals, which cannot overflow for fewer than 2^31 rows and which the compiler vectorizes,
then checks that the combined total fits in 64 bits.

### Running totals

`Accumulator.distinct(acc, descending)` turns an empty accumulator into one that keeps each value of a group once, in
a `GroupTable` of group and value. `finish` then feeds those values to an accumulator like `acc`.

For [window functions](execution.md#window-functions) an `Accumulator` can turn its groups into running totals.
`running(first)` adds to each group the total of the group before it, unless `first` is true for it.
`append(other, group_count)` puts the groups of another accumulator behind the first `group_count` of this one.

### Quantiles of a range

`RowRanks` finds the k-th smallest value of any range of rows in a partition. `sorted_partitions` sorts the rows of each
partition, which gives each row a place. The places are kept as a wavelet matrix: one array of bits for each binary digit,
with the rows ordered anew for every digit. To find a value, `row_at` counts at each digit how many rows of the range have
a 0 there. That tells whether the value it looks for has a 0 or a 1, and where the range goes on in the next array. A
partition of a million rows takes 20 steps.

## Frames of a window

`key_changes(keys, from, to)` returns the rows where a key differs from that of the row before, as `GROUP BY` compares
them. In sorted rows that is where partitions and groups of ties start.

`RangeSearch` finds one end of a `RANGE` frame with an offset by binary search in the sorted key. Integers, decimals, dates and
times compare the distance between two keys with the offset in 128 bits, so nothing overflows. Floats follow
PostgreSQL: `NaN` is only near other `NaN`s.

## Sorting

`sort_indices(keys, orders)` returns the row order for one or more key columns; `take` then
reorders any column. Each `SortKey` sets the direction and where nulls go. `SortKey.asc()` puts
nulls last and `SortKey.desc()` puts them first, as PostgreSQL does by default. Equal rows keep
their input order. `top_n(keys, orders, limit)` returns the first `limit` rows of that order
using a heap, without sorting everything, for `ORDER BY ... LIMIT`.

`sort_run` and `top_n_run` return a `SortedRun`: the row order plus the encoded keys. Workers sort
each morsel into a run, and `merge_runs(runs, limit)` merges them with a heap of run
heads into `RunRow { run, row }` pairs. On equal keys the earlier run comes first, so merging runs
of consecutive morsels in order gives exactly the order of one stable sort over all the rows.
Runs must have the same key types and orders. `split_runs(runs, parts)` samples keys from every run
to pick `parts - 1` splitter keys, and cuts each run where its keys reach a splitter (a binary search),
so range `p` of every run holds the same keys and equal keys are never split between ranges.
`merge_run_range(runs, cuts, p)` merges range `p` of all runs; merging the ranges one after another
gives the same rows as `merge_runs`, so workers can merge different ranges at the same time.

Each row's keys are encoded into bytes that compare in the right order with a plain byte comparison:
a null marker, then big-endian integers with the sign bit flipped (16 bytes for a decimal, whose
scale is the same in every row), floats mapped so that `NaN` is the largest value and `-0.0` equals
`0.0`, and strings with an end marker so that a prefix sorts first. Descending keys invert their
bytes. Sorting compares an 8-byte prefix of each encoding first and falls back to the full bytes on
ties.

Fixed-width keys are ordered twice over the same words: as radix words for the counting passes, and
as the run's encoded bytes for merging. The words are built once per key; `sort_indices` orders rows
from the words alone and never writes the bytes, while `sort_run` and `sort_keys` write the run's
bytes from the words when the run is emitted, so a key column is read once instead of once per
representation. A narrow signed key skips the radix passes over its sign-extension bytes, which its
sign byte already orders by, and a key whose markers are equal in every row skips the marker pass.
When every key has the same width in every row, the run offsets are `r * width` and need no widths
pass.
