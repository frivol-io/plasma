# CAST

```sql
CAST(expr AS type)
expr::type
```

`CAST` converts a value to another type and raises an error when the value doesn't fit. The error
names the value and the target type. Both return `NULL` for a `NULL` input, and both raise an error
when the two types can't convert at all.

```{doctest}
>>> import plasma as pm
>>> pm.sql("""
...     SELECT
...         CAST('42' AS INTEGER) AS n, 42::text AS s,
...         CAST(1 AS DOUBLE PRECISION) AS f,
...         CAST(TRUE AS text) AS b
... """).to_arrow().to_pydict()
{'n': [42], 's': ['42'], 'f': [1.0], 'b': ['true']}
>>> pm.sql("SELECT CAST('abc' AS INTEGER)")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: cannot cast 'abc' to Int32; use TRY_CAST
    to get NULL instead
```

`TRY_CAST` does not exist yet: the parser reads it as a function call and refuses it.

| From | To | Rules |
|---|---|---|
| Integer or float | Integer | Out-of-range values are errors. Floats round half to even (`2.5` gives `2`); `NaN` and infinity are errors. |
| Integer or float | Float | `Float32` rejects finite values beyond its range. |
| Integer | Boolean | `0` is `false`, anything else is `true`. |
| Boolean | Integer | `true` is `1`, `false` is `0`. |
| Number or boolean | String | Floats print the shortest text that reads back the same: `100`, `1.5`, `1e+20`, `NaN`, `Infinity`. Booleans print `true` and `false`. |
| String | Integer | Leading and trailing whitespace and a `+` or `-` sign are allowed. `'1.5'` is an error. |
| String | Float | Decimal and exponent forms, plus `NaN`, `Infinity` and `-Infinity` in any case. Values too large for the type are errors. |
| Integer | Decimal | Values with too many digits before the point are errors. |
| Float | Decimal | The first 15 significant digits of a double and 6 of a real count, as in PostgreSQL, then the value rounds half away from zero to the scale. `NaN` and infinity are errors. |
| String | Decimal | Leading and trailing whitespace, a sign and an exponent are allowed. Rounds half away from zero to the scale. `NaN`, `Infinity`, and PostgreSQL 16's `0x10` and `1_000` are errors. |
| Decimal | Decimal | Rounds half away from zero when the scale gets smaller. Values that do not fit the new type are errors. |
| Decimal | Integer | Rounds half away from zero (`2.5` gives `3`). Out-of-range values are errors. |
| Decimal | Float | The nearest float. |
| Decimal | String | Every digit of the scale: `1.50`. |
| String | Boolean | `true`, `t`, `yes`, `y`, `on`, `1` and `false`, `f`, `no`, `n`, `off`, `0`, in any case. |
| String | Date | `YYYY-MM-DD`. Impossible dates such as `2023-02-29` are errors. |
| String | Timestamp | `YYYY-MM-DD HH:MM[:SS[.fraction]]`, with a space or `T` between date and time, or a date alone for midnight. Up to nine fraction digits. An offset may follow, also after a space: `Z`, `UTC`, `+02`, `+0230`, `+02:30` or `+02:30:15`. A `timestamp with time zone` uses it, and the column's zone when there is none; a `timestamp` ignores it, as in PostgreSQL. |
| Date or timestamp | String | `YYYY-MM-DD` and `YYYY-MM-DD HH:MM:SS[.fraction]`, with trailing zeros of the fraction removed. A `timestamp with time zone` is shown in its zone with the offset, as in PostgreSQL: `2024-03-01 10:00:00+00`, `2024-03-01 15:30:00+05:30`. |
| Date or timestamp | Date or timestamp | A timestamp keeps its date when cast to a date; a date becomes midnight. Between a `timestamp with time zone` and a date or `timestamp`, the wall clock time in the zone is kept; between two zones, the point in time is. |
| String | Interval | quantities with units, as in `1 day 02:03:04.5`, or a clock time, as in `26:03:04`; `ago` negates. Months and years are refused. |
| Interval | String | the way PostgreSQL prints an interval, `1 day 02:03:04.5`; a zero clock is left out when there are days, as in `1 day`, and a negative interval negates both parts, as in `-1 day -02:03:04` |
| Interval | Interval | the target's `n`; finer digits are cut off when it is coarser |

```{doctest}
>>> pm.sql("""
...     SELECT
...         CAST(1.5 AS text) AS a,
...         CAST(CAST(1e20 AS double precision) AS text) AS b,
...         CAST('NaN'::double precision AS text) AS c,
...         CAST(DATE '2024-01-31' AS text) AS d,
...         CAST(TIMESTAMP '2024-01-31 08:30:00' AS text) AS e,
...         CAST(CAST('2024-02-29' AS date) AS text) AS f,
...         CAST(INTERVAL '1 day 02:03:04.5' AS text) AS g,
...         CAST(CAST('26:03:04' AS interval) AS text) AS h
... """).to_arrow().to_pydict()
{'a': ['1.5'],
 'b': ['1e+20'],
 'c': ['NaN'],
 'd': ['2024-01-31'],
 'e': ['2024-01-31 08:30:00'],
 'f': ['2024-02-29'],
 'g': ['1 day 02:03:04.5'],
 'h': ['1 day 02:03:04']}
```

Not every cast exists yet; these are errors that say so, for example casting a string without a
type to `bytea` (`'\x61'::bytea`; use `decode('61', 'hex')` instead), or a `time` to
`text`:

```{doctest}
>>> pm.sql("SELECT CAST('08:30:00' AS time)")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: Plasma cannot cast unknown to time(6) yet;
    rewrite CAST('08:30:00' AS time(6)) without it
```

Time zones are UTC or a fixed offset such as `+02:00`. A column in a named zone such as `Europe/Amsterdam`, which can
come from Parquet or Arrow data, casts to other zones, but a cast that needs its offset is an error naming the zone. To read such a
column as its local time, use [`AT TIME ZONE`](date-functions.md#at-time-zone).

## Differences from PostgreSQL

- `TRY_CAST` does not exist yet.
- A string without a type cannot be cast to `bytea`, and `time` and `time with time zone` cannot
  be cast to `text`; those casts are errors. `date`, `timestamp` and `interval` cast to `text` as
  shown above. Casting text to an `interval` reads the same text that an interval prints, and
  `CAST('1.5 seconds' AS interval(0))` cuts the fraction to whole seconds.
- PostgreSQL casts between more type pairs implicitly in some places; Plasma's implicit casts are
  exactly the ones in the [table](data-types.md#casts).
