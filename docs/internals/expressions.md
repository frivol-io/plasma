# Expressions

`pkg/planner/plan` holds the expressions that SQL and the DataFrame API share. Projections, filters,
aggregates and sort keys are all built from them.

## Unbound and bound

There are two types, so a function's signature says which kind it needs:

| | `Expr` | `BoundExpr` |
|---|---|---|
| Built by | the SQL front end and the DataFrame API | the binder, then the optimizer |
| Columns | `ColumnName`: a name with optional qualifiers | `BoundColumn`: the position in the input, with type and nullability |
| Functions | a name | `BoundFunction`: a name, return type and `NullRule` |
| Checks | shape only, for example that `CASE` has a branch | types, using the [type rules](../sql/data-types.md) |
| Reports | | `data_type()` and `nullable()` |

Both are read-only from outside the package. `op()` says what a node does and `args()` returns its
arguments:

| `Op` | Arguments |
|---|---|
| `Column`, `Literal` | none |
| `Not`, `Negate`, `IsNull`, `Cast`, `Alias` | the input |
| `Binary` | left, right |
| `Between` | input, low, high |
| `InList` | input, then the values |
| `Like` | input, pattern, then the escape character if `has_escape` |
| `Case` | the operand if `has_operand`, then each `WHEN` and its `THEN`, then `ELSE` if `has_else` |
| `Function` | the arguments |
| `Aggregate` | the arguments, then the filter if `has_filter`; no arguments prints as `*` |
| `Window` | what its `WindowShape` says, in this order: the inputs, the filter if `has_filter`, the partition keys, the order keys, and the offsets of the frame |

`Cast` with `or_null` is `TRY_CAST`.

## Building bound expressions

The `BoundExpr` constructors do the type checking, so an invalid bound expression cannot exist:

- Implicit casts become `Cast` nodes. `smallint + integer` is stored as
  `CAST(a AS integer) + b`, and an operator always gets the types it computes with.
- An untyped `NULL` becomes a typed null, and a quoted string next to text becomes text. A quoted
  string next to another type gets a `Cast`, which constant folding can evaluate.
- `BETWEEN`, and `CASE` with an operand, compare all their values at one type: the comparison type of
  all of them. For `x BETWEEN 1 AND high`, where `high` is `double precision`, both
  comparisons use `double precision`. `IN` uses the common type.
- An alias may only be the outermost node, and aggregates cannot be nested.

The binder resolves names, picks functions, and passes them arguments of the right type;
`BoundExpr.coerce` converts an argument in an implicit or assignment context.

`nullable()` is false only if the expression can never be null. For functions it follows the
`NullRule`: `Never`, `AnyArgument`, `EveryArgument` (such as `coalesce`) or `Possible`. An aggregate
with a `FILTER` may see no rows, so it is nullable unless its rule is `Never`.

## Literals

A `Literal` is a value and a type. Integers and decimals are exact: `1.50` is the integer 150 with
type `decimal(3, 2)`. `Literal.number` reads a written number and picks the smallest of `integer`,
`bigint` and `decimal` for whole numbers, and `decimal` for numbers with a point or an exponent. A
number that needs more than 38 digits is an error. `Literal.quoted` is a string whose type comes from
its context, and `Literal.text` is a string known to be text; both print as `'...'`.

Arithmetic between two exact literals is computed while binding, keeping the scale the digits spell:
`1.10 + 2.20` binds as the literal `3.30` at `decimal(3, 2)`, and a result that would need more than
38 digits is an error at bind time. Integer-only pairs, division and operands that are not exact
literals are left to the optimizer's constant folding.

Two literals are equal when their types and bits are, so `NaN` equals `NaN` and `0.0` differs from
`-0.0`.

## Printing

`to_sql()` prints an expression as SQL for `EXPLAIN` and error messages. It adds parentheses only
where [PostgreSQL's operator precedence](https://www.postgresql.org/docs/current/sql-syntax-lexical.html#SQL-PRECEDENCE)
needs them to keep the meaning:

- `+`, `-`, `*`, `/`, `%`, `AND` and `OR` group to the left, so `a - (b - c)` keeps its parentheses.
- Comparisons, `IS`, `BETWEEN`, `IN` and `LIKE` do not chain: `(a = b) = c`.
- A minus in front of another minus gets parentheses, `-(-a)`, because `--` starts a comment.

A literal prints with a `CAST` when the bare text would get another type: `CAST(1 AS smallint)`.
Strings and names with control characters print as `E'...'` and `U&"..."`, so that data cannot
break a line or send commands to a terminal.

Identifiers are quoted if they are reserved words or contain anything except `a-z`, `0-9` and `_`. The
list of reserved words is in this package, because `plasma.sql` depends on `plasma.plan` and not the
other way round. When the SQL lexer's keywords change, update `is_reserved_word` too.

## Traversal and rewriting

These work on both kinds of expression:

- `walk` visits a node, then its arguments from left to right. The visitor can skip a node's
  arguments or stop.
- `contains` says whether any node passes a test.
- `rewrite` replaces nodes, arguments first. What the callback returns is not visited again. In a bound
  expression a replacement must have the type of the node it replaces, because the nodes above were
  checked against it. Nullability is worked out again.

## Deep nesting

Queries can nest expressions as deeply as they like, so nothing in this package recurses over a tree.
Building, cloning, comparing, printing, walking, rewriting and freeing an expression take a fixed
amount of stack, and there is no depth limit. Tests do all of these on trees 200,000 levels deep. Code
elsewhere should use `walk` and `rewrite` instead of recursion.
