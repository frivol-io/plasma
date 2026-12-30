# Substrait

A logical plan exports to a [Substrait](https://substrait.io) protobuf `Plan` and imports back from
one: `plasma.substrait.to_substrait` writes the bytes and `plasma.substrait.from_substrait` reads
them (`pkg/planner/substrait/substrait.blood`). Substrait is the cross-engine plan interchange
format, so this is the door to sending a Plasma plan to another Substrait-speaking engine (or
reading one from it); the in-process format remains [plan JSON](plan-json.md), which carries
everything including nodes Substrait does not model.

The wire format itself is written by `pkg/libs/protobuf`, a minimal protobuf encoder and decoder
(`wire.blood`): varints, tags, length-delimited fields and the fixed 32/64-bit wire types. Plasma
uses protobuf without generated code, so the Substrait messages are assembled field by field —
the field numbers below are the ones in the upstream `substrait/proto` definitions.

Both functions speak Substrait version 0.37 (`VERSION_MAJOR`/`MINOR`/`PATCH`), and both refuse —
with a `SubstraitError` that names the offending node or expression — anything outside the
supported subset instead of writing a plan another engine would misread.

## Plan mapping

A `Plan` becomes one `PlanRel` holding a `RelRoot` whose `input` is the mapped relation tree and
whose `names` are the plan's output column names. Every relation also gets a `RelCommon` with
`direct` (no emit mapping except in `Project`, see below) and, where Plasma has names, a
`hint.output_names`.

| Plasma node | Substrait relation | Notes |
|---|---|---|
| `Scan` | `ReadRel` (field 1) | `base_schema` from the table fields, `named_table.names = [source]`, a `projection` mask when `columns` is not the identity, and the scan filter in `filter` |
| `Filter` | `FilterRel` (field 2) | `condition` is the mapped expression |
| `Project` | `ProjectRel` (field 7) | one expression per field; `common.emit.output_mapping` is `[width..width+k-1]` so the projection appends; `hint.output_names` carries the expression names |
| `Aggregate` | `AggregateRel` (field 4) | one `Grouping` whose `expression_references` index the grouping expressions, one `Measure` per aggregate, `grouping_expressions` and `measures` |
| `Sort` | `SortRel` (field 5) | one `SortField` per key: the expression plus a `direction` (1–4 for asc/desc × nulls first/last) |
| `Limit` | `FetchRel` (field 3) | `offset` and `count` as `i64` literal expressions (omitted when zero/absent) |
| `Join` | `JoinRel` (field 6) | `type` 1–9 for the join kind; an inner join without a condition becomes `CrossRel` (field 12) |

Function calls are collected while encoding: each distinct function name gets the next
`function_anchor` (from 1) and a declaration in `Plan.extensions`, pointing at an
`extension_urns` entry. The standard URNs are used for the Substrait-defined functions
(`functions_arithmetic`, `functions_boolean`, `functions_comparison`, `functions_string`,
`functions_aggregate_generic`); Plasma's own scalar functions go under
`extension:frivol.io:plasma_functions` so a reader can tell them apart.

## Expression mapping

| Plasma expression | Substrait expression |
|---|---|
| column | `selection` — a `FieldReference` with `root_reference` and a `struct_field` whose `field` is the column index |
| literal | `literal` — the matching `Literal` field (boolean, i32/i64/u32/u64, f32/f64, string, binary, date, time, timestamp, decimal as 16 little-endian bytes, …) |
| `NOT`, negation, `AND`/`OR`, arithmetic, comparisons, `IS [NOT] NULL`, `IS [NOT] DISTINCT FROM` | `scalar_function` with the standard name (`not`, `negate`, `and`, `or`, `add`, `subtract`, `multiply`, `divide`, `modulus`, `equal`, `not_equal`, `lt`, `lte`, `gt`, `gte`, `is_null`, `is_not_null`, `is_distinct_from`, `is_not_distinct_from`) |
| `BETWEEN` | `and` of the two comparisons |
| `IN (list)` | `singular_or_list` over the list elements |
| `LIKE` | `like` (two-argument form) |
| `CAST` | `cast` with the target `Type` |
| `CASE` | `switch_expression` for `CASE x WHEN …`, `if_then` chains for plain `CASE WHEN …` |
| scalar function call | `scalar_function` with the function's name and URN |
| aggregate call | `aggregate_function` inside a measure, with `invocation` for `DISTINCT` |

Types map one to one onto `Type` (`i32`, `i64`, `f64`, `string`, `decimal` with precision and
scale, timestamps with `UTC` timezone, structs for the scan schema, and so on). Column names are
encoded dotted as `qualifier.name` when qualified, plain `name` otherwise; a name that itself
contains a dot is the one collision this cannot express.

## Import

`from_substrait` walks the relation tree and rebuilds every node through `Plan.from_parts`, every
expression through the same constructors the binder uses (`bind_function`, `bind_aggregate`, …),
so schemas, types and nullability are recomputed, never trusted from the wire: a document cannot
disagree with itself, and a malformed one is refused with a `SubstraitError` saying what is wrong.
The proto3 rule that zero values are omitted is handled — an absent `struct_field.field` reads as
column 0, and packed repeated varints (`emit.output_mapping`, grouping references) are unpacked.

## What is refused or widened

Refused with a `SubstraitError`: `Values`, `Union`/`Intersect`/`Except`, `Window`, `Apply`,
`Recursive` and other unsupported nodes; `SIMILAR TO` and regex expressions; `LIKE` with an escape
or `IGNORE CASE`; window and aggregate-window calls; `DISTINCT` in a non-aggregate context; and
unsigned literals above `i64::MAX` (Substrait has `u32`/`u64` literals, but Plasma's unsigned ints
widen to `i32`/`i64` on import, so a value that does not fit is refused rather than wrapped).
Timestamps with a named timezone other than `UTC` are refused too.

## Tests

`pkg/planner/substrait/substrait_tests.blood` round-trips every supported node and expression form
(`to_substrait` then `from_substrait` equals the original plan), checks each refusal, and writes
`tests/golden/substrait/*.txt` — the hex of the exported `Plan` for a few queries, checked byte for
byte. Interop with the official library is covered from both sides in `tests/substrait/`: the
pytest suite parses every golden export with the `substrait` Python package, parses the
`.pb` fixtures that `make_fixtures.py` wrote with that library, and re-runs the Blood test that
imports them. Regenerate the fixtures with
`uv run --no-project --with substrait python tests/substrait/make_fixtures.py`.
