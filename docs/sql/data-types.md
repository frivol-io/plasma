# Data types

The rules follow the SQL standard, and PostgreSQL where the standard leaves the choice open.
[Differences from PostgreSQL](#differences-from-postgresql) lists the exceptions. [CAST](cast.md) lists which casts exist.

```{doctest}
>>> import plasma as pm
>>> pm.sql("""
...     SELECT
...         pg_typeof(1) AS int, pg_typeof(10000000000) AS big,
...         pg_typeof(1.5) AS dec, pg_typeof(1e20) AS exp,
...         pg_typeof('x') AS str, pg_typeof(TRUE) AS bool,
...         pg_typeof(NULL) AS nil
... """).to_arrow().to_pydict()
{'int': ['integer'],
 'big': ['bigint'],
 'dec': ['decimal(2, 1)'],
 'exp': ['decimal(21, 0)'],
 'str': ['unknown'],
 'bool': ['boolean'],
 'nil': ['unknown']}
```

## Types

| SQL type | Holds | Arrow type |
|---|---|---|
| `boolean` | true or false | `Boolean` |
| `tinyint`, `smallint`, `integer`, `bigint` | signed integers of 8, 16, 32 and 64 bits | `Int8` to `Int64` |
| `utinyint`, `usmallint`, `uinteger`, `ubigint` | unsigned integers of 8, 16, 32 and 64 bits | `UInt8` to `UInt64` |
| `real`, `double precision` | floating point, 32 and 64 bits | `Float32`, `Float64` |
| `decimal(p, s)` | exact numbers with `p` digits, `s` of them after the point; `p` is 1 to 38, `s` is 0 to `p` | `Decimal128` |
| `text` | UTF-8 text | `Utf8View` |
| `bytea` | bytes | `BinaryView` |
| `date` | a calendar day | `Date32` |
| `time(n)` | a time of day | `Time32`, `Time64` |
| `timestamp(n)` | a date and time without a time zone | `Timestamp` without a timezone |
| `timestamp(n) with time zone` | a point in time | `Timestamp` with a timezone |
| `interval day to second(n)` | a length of time | `Duration` |

`n` is the number of digits after the second: 0, 3, 6 or 9, the units Arrow has.

Some Arrow types differ only in how they store values. They share one SQL type:

- `Utf8`, `LargeUtf8` and `Utf8View` are `text`
- `Binary`, `LargeBinary` and `BinaryView` are `bytea`
- `Date32` and `Date64` are `date`

An Arrow timestamp with an empty string as its timezone has no time zone. Arrow decimals with a negative scale,
or a scale larger than the precision, give an error, because the SQL standard does not allow them.

`NULL` and quoted literals start with the type `unknown` and take their type from the context.

## Casts

An **implicit** cast happens wherever another type is needed. An **assignment** cast also happens when
a value is stored in a column, as in `INSERT`. An **explicit** cast must be written with `CAST`.

| From | Implicit | Assignment | Explicit |
|---|---|---|---|
| `unknown` | every type | | |
| integers | integers that hold every value, `real`, `double precision`, `decimal` with enough digits | other integers and decimals, `text` | `boolean` |
| `decimal` | `decimal` with enough digits, `real`, `double precision` | other decimals, integers, `text` | |
| `real` | `double precision` | integers, `decimal`, `text` | |
| `double precision` | | integers, `decimal`, `real`, `text` | |
| `boolean` | | `text` | integers |
| `text` | | | every type |
| `bytea` | | `text` | |
| `date` | `timestamp`, `timestamp with time zone` | `text` | |
| `time` | `interval` | `text` | |
| `timestamp` | `timestamp with time zone` | `date`, `time`, `text` | |
| `timestamp with time zone` | | `timestamp`, `date`, `time`, `text` | |
| `interval` | `interval` with more digits | `time`, `text`, `interval` with fewer digits | |

Any other cast is an error. More digits after the second is implicit; fewer needs an assignment.

A decimal has enough digits when it keeps every digit on both sides of the point. A `decimal(38, s)`
target only has to keep the digits after the point, since no decimal type is wider. A value that does
not fit is an error.

## Common type

`CASE`, `COALESCE`, `UNION`, `INTERSECT`, `EXCEPT`, `VALUES` and `IN` lists need one type for all their inputs:

| Inputs | Common type |
|---|---|
| only `unknown` | `text` |
| `unknown` and another type | the other type |
| integers of the same sign | the wider one |
| signed and unsigned integers | the signed type if it is wider, otherwise the next wider signed type; with `ubigint`, `decimal(20, 0)` |
| integers and `decimal` | `decimal` with the most digits before the point and the most after it |
| any number and `real` | `real` |
| any number and `double precision` | `double precision` |
| `date` and `timestamp` | `timestamp` |
| `date` or `timestamp`, and `timestamp with time zone` | `timestamp with time zone` |
| the same type with different `n` | the larger `n` |
| anything else | error |

In a decimal, integers count as 3 digits (8 bits), 5 (16 bits), 10 (32 bits), 19 (`bigint`) or 20
(`ubigint`). Two timestamps with different time zones become UTC; the points in time do not change.

Comparisons use the same rules with two exceptions: `real` with any other number compares as
`double precision`, and `time` with `interval` compares as `interval`.

## Arithmetic

| Operands | Result |
|---|---|
| two integers | their common type; `/` drops the fraction |
| integer or `decimal`, and `decimal` | `decimal`, see below |
| two `real` | `real` |
| `real` or `double precision`, and any number | `double precision` |

The result is not widened to avoid overflow: `integer + integer` is `integer`, and a result that does
not fit is an error.

`ubigint` with a signed integer uses decimal arithmetic. Decimal division would keep the fraction, so
`ubigint / integer` is an error that asks for a cast: to `bigint` to drop the fraction, or to `decimal`
to keep it.

Negating an unsigned integer gives the next wider signed type (`decimal(20, 0)` for `ubigint`).

### Decimal

For `decimal(p1, s1)` and `decimal(p2, s2)`, where `i1 = p1 - s1` and `i2 = p2 - s2`:

| Operator | Digits before the point | Scale |
|---|---|---|
| `+`, `-` | `max(i1, i2) + 1` | `max(s1, s2)` |
| `*` | `p1 + p2 - s1 - s2` | `s1 + s2` |
| `/` | `i1 + s2` | `max(s1, s2, 16)` |
| `%` | `min(i1, i2)` | `max(s1, s2)` |

The precision is the sum of the two columns. When it exceeds 38:

- `+`, `-`, `*` and `%` keep the scale and use precision 38. The result is exact, and a value with too
  many digits is an error. Plasma never rounds these silently.
- `*` with a scale above 38 is an error when the query is planned. Cast one side to a smaller scale.
- `/` gives up digits after the point until the precision is 38, but keeps at least
  `max(s1, s2, 6)` of them.

| Expression | Result type |
|---|---|
| `decimal(10, 2) + decimal(5, 4)` | `decimal(13, 4)` |
| `decimal(10, 2) * decimal(5, 3)` | `decimal(15, 5)` |
| `decimal(10, 2) / decimal(5, 3)` | `decimal(27, 16)` |
| `decimal(10, 2) % decimal(5, 3)` | `decimal(5, 3)` |
| `decimal(38, 10) * decimal(38, 10)` | `decimal(38, 20)` |
| `decimal(38, 0) / decimal(38, 0)` | `decimal(38, 6)` |

```{doctest}
>>> pm.sql("""
...     SELECT
...         pg_typeof(CAST(1.5 AS decimal(10, 2))
...             + CAST(1.0001 AS decimal(5, 4))) AS plus,
...         pg_typeof(CAST(1.5 AS decimal(10, 2))
...             * CAST(1.001 AS decimal(5, 3))) AS times,
...         pg_typeof(CAST(1.5 AS decimal(10, 2))
...             / CAST(1.001 AS decimal(5, 3))) AS divided,
...         pg_typeof(CAST(1.5 AS decimal(10, 2))
...             % CAST(1.001 AS decimal(5, 3))) AS rem
... """).to_arrow().to_pydict()
{'plus': ['decimal(13, 4)'],
 'times': ['decimal(15, 5)'],
 'divided': ['decimal(27, 16)'],
 'rem': ['decimal(5, 3)']}
```

### Dates and times

| Expression | Result |
|---|---|
| `date + integer`, `integer + date`, `date - integer` | `date`, counting days |
| `date - date` | `integer`, in days |
| `date` or `timestamp`, `+` or `-` an `interval` or `time` | `timestamp` |
| `interval` or `time`, `+` a `date` or `timestamp` | `timestamp` |
| `timestamp - timestamp`, `timestamp - date`, `date - timestamp` | `interval` |
| `time + interval`, `interval + time`, `time - interval` | `time` |
| `time - time`, `interval - time` | `interval` |
| `interval + interval`, `interval - interval` | `interval` |
| `interval * number`, `number * interval`, `interval / number` | `interval` |

`timestamp with time zone` works like `timestamp` and keeps its time zone. The result has the larger
`n` of the two operands. `bigint` and `uinteger` day counts need a cast to `integer`.

```{doctest}
>>> pm.sql("""
...     SELECT
...         CAST(DATE '2024-01-31' + INTERVAL '1' DAY AS text)
...             AS date_plus,
...         CAST(DATE '2024-01-31' - DATE '2024-01-01' AS integer)
...             AS date_minus_date,
...         CAST(TIMESTAMP '2024-01-02 00:00:00'
...             - TIMESTAMP '2024-01-01 00:00:00'
...             = INTERVAL '1' DAY AS text) AS ts_diff,
...         CAST(INTERVAL '1 day 02:03:04.5' AS text) AS printed,
...         CAST(TIMESTAMP '2024-02-29 13:45:59.123456'
...             + INTERVAL '1 day' AS text) AS moved,
...         CAST(INTERVAL '3 hours' * 2 AS text) AS scaled
... """).to_arrow().to_pydict()
{'date_plus': ['2024-02-01 00:00:00'],
 'date_minus_date': [30],
 'ts_diff': ['true'],
 'printed': ['1 day 02:03:04.5'],
 'moved': ['2024-03-01 13:45:59.123456'],
 'scaled': ['06:00:00']}
```

An `unknown` operand takes the type of the other one, except where PostgreSQL reads it differently:
next to `+`, a `timestamp` or `time` makes it an `interval`; next to an `interval`, `*` and `/` make it
`double precision`. `date + unknown` and `unknown + unknown` are errors.

(differences-from-postgresql)=
## Differences from PostgreSQL

- PostgreSQL has no `tinyint` or unsigned integers. The rules for them above are Plasma's own.
- `decimal` holds at most 38 digits, and every result has a fixed precision and scale. PostgreSQL
  picks the scale of a quotient from its values, so it can show more or fewer digits. Plasma's
  quotient is the exact value rounded half away from zero to the declared scale.
- `%` also works on `real` and `double precision`.
- Every integer type casts to and from `boolean` explicitly; in PostgreSQL only `integer` does.
- Intervals hold days to seconds. Years and months are not supported.
- `n` is 0, 3, 6 or 9. PostgreSQL allows 0 to 6.
