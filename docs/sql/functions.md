# Functions

:::{note}
Status: Plasma checks calls to these functions, works out their types and runs them. Casts between some
types, such as `time` and text, do not exist yet.
:::

Arguments are converted if an [implicit cast](data-types.md#casts) exists. A function that is not listed
here gives an error.

## Aggregate functions

| Function | Input | Result | Null if |
|---|---|---|---|
| `count(*)` | | `bigint` | never |
| `count(x)` | any type | `bigint` | never |
| `sum(x)` | signed integers | `bigint` | every input is null |
| | unsigned integers | `ubigint` | |
| | `real`, `double precision` | `double precision` | |
| | `decimal(p, s)` | `decimal(38, s)` | |
| `avg(x)` | integers, `real`, `double precision` | `double precision` | every input is null |
| | `decimal(p, s)` | the type of `sum(x) / count(x)`: `decimal(38, max(s, 6))` | |
| `min(x)`, `max(x)` | any type but `boolean` | the type of `x` | every input is null |

They skip nulls. Over no rows, `count` is 0 and the others are null. `DISTINCT` uses each value once, and
`FILTER (WHERE condition)` uses only the rows that meet the condition. With `OVER` they are
[window functions](window-functions.md).

Aggregates cannot be nested, and can only be used in `SELECT`, `HAVING` and `ORDER BY`.

The functions that only work with `OVER`, such as `rank` and `lag`, are on the page about
[window functions](window-functions.md#functions).

## Other functions

| Function | Result | Null if |
|---|---|---|
| `coalesce(x, ...)` | the first value that is not null | every input is null |
| `extract(field FROM value)` | one part of a [date or timestamp](date-functions.md), as a decimal | the value is null |
| `greatest(x, ...)`, `least(x, ...)` | the largest or smallest value; nulls are skipped | every input is null |
| `length(text)` | the number of characters, as `integer` | the input is null |
| `lower(text)`, `upper(text)` | the text in lower or upper case | the input is null |
| `nullif(a, b)` | null when `a = b`, otherwise `a` | `a` is null, or `a = b` |
| `pg_typeof(x)` | the name of `x`'s type, such as `integer` or `text`; the argument is not evaluated | never |
| `substring(text, start [, length])` | the characters from position `start`, counting from 1; also written `substring(text FROM start FOR length)` | any input is null |
| `to_date(text, format)`, `to_timestamp(text, format)` | the [date or timestamp](date-functions.md#to_date-and-to_timestamp) that the format pattern describes | any input is null |
| `trim(text)` | the text without spaces at both ends | the input is null |

`coalesce`, `greatest` and `least` return the [common type](data-types.md#common-type) of their
arguments. `start` and `length` are `integer`.

## Differences from PostgreSQL

- `sum(bigint)` is `bigint`, and a sum that does not fit is an error. PostgreSQL returns `numeric`.
- `avg` of integers is `double precision`. PostgreSQL returns `numeric`.
- `sum(real)` is `double precision`. PostgreSQL returns `real`.
- `sum` and `avg` do not take intervals or times yet.
- `min` and `max` also take `bytea`, which PostgreSQL 16 refuses.
- `length` does not take `bytea`, and `substring` does not take regular expressions.
