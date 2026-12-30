# Plan JSON

A logical plan, or any fragment of one, serializes to JSON and back: `Plan.to_json` writes it and
`Plan.from_json` reads it (`pkg/planner/plan/serialize.blood`), and `BoundExpr.to_json` /
`BoundExpr.from_json` do the same for a single expression tree. This is what ships a plan between
processes later ([distributed execution](design.md#distributed-execution-later)); the network
transport itself is not built yet. For interchange with other engines, the supported subset of the
plan also exports to Substrait protobuf ([Substrait](substrait.md)).

Plasma is pre-alpha and the format is versioned but not yet stable across releases: `JSON_VERSION`
goes up when the fields change.

## Shape

A plan is one object per node, with the schema version on every node so a fragment stands alone:

```json
{
  "version": 1,
  "op": { "Limit": { "count": 5, "offset": 2 } },
  "inputs": [
    {
      "version": 1,
      "op": {
        "Scan": {
          "source": "t",
          "table": [],
          "columns": [0],
          "filter": null
        }
      },
      "inputs": []
    }
  ]
}
```

- `version` is `JSON_VERSION` (currently `1`). `Plan.from_json` refuses any other version, so a reader
  never guesses at a schema it does not know.
- `op` is the node's `Operation`, one JSON object per variant, named exactly as the variant
  (`Scan`, `Values`, `Filter`, `Project`, `Aggregate`, `Join`, `Apply`, `Window`, `Sort`, `Limit`,
  `Union`, `Intersect`, `Except`, `Recursive`, `LastRound`), with the variant's fields inside.
  A variant without data, such as `Union`, is just its name as a string.
- `inputs` are the child plans, recursively.

An expression is `{"op": ..., "args": [...]}`, with `op` one object per `Op` variant
(`Column`, `Literal`, `Not`, `Negate`, `Binary`, `IsNull`, `Between`, `InList`, `Like`, `Similar`,
`Regex`, `Cast`, `Case`, `Function`, `Aggregate`, `Window`, `Alias`) and `args` the child
pressions, in the order the constructors take them: a `Case` lists its operand, then its
`WHEN`/`THEN` pairs, then its `ELSE`; an `Aggregate` with a `FILTER` lists the filter last; a
`Like` with an escape lists it last.

Types, names, functions, literals and window shapes have their own JSON forms
(`JsonType`, `JsonColumnName`, `JsonBoundFunction`, `JsonLiteral`/`JsonValue`, `JsonWindowShape`
and friends in the same file). Two details worth knowing:

- Reals and doubles are written as their IEEE 754 bit patterns, because JSON has no `NaN` or
  infinity; an exact number is the two 64-bit halves of its `Int128`; a decimal type is its
  precision and scale.
- A column is its position (`index`), whether it is an `outer` column of an `Apply`, its type and
  nullability; its `name` is carried along for display only, exactly as in the in-memory plan.

## What is not written

Everything the constructors recompute: a node's schema, an expression's type and nullability, and
the casts the binder inserted are all derived from `op` and `args`. `Plan.from_json` rebuilds every
node through `Plan.from_parts` and every expression through the same constructors that bound it, so
a document cannot disagree with itself: a schema that does not match, a decimal precision above 38,
an argument count that does not fit, or a node with the wrong number of inputs is refused with a
`PlanFormatError` that says what is wrong, instead of building a plan that crashes later.

The mirror types in `serialize.blood` are deliberately separate from `Operation`, `Op` and friends:
changing an internal struct does not silently change the wire format, and the version field is the
place where a change is announced.

## Tests

`serialize_tests.blood` round-trips every `Operation` and every `Op` variant (including every literal
value kind, NaN and infinities as bit patterns, and outer columns of an `Apply`), and refuses
documents that are not plans. `tests/golden/plan_json/` holds the pretty-printed JSON of a few
queries — a filter/sort/limit, a join with an `EXISTS` subquery, an aggregation, a window, the
expression forms, set operations, `VALUES` and both recursive queries — checked byte for byte, so a
format change shows up in review as a diff.
