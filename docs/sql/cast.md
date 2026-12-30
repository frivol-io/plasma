# CAST

:::{note}
Status: the cast kernels exist; SQL syntax for `CAST` and `TRY_CAST` comes with the SQL parser.
:::

```sql
CAST(expr AS type)
TRY_CAST(expr AS type)
```

`CAST` converts a value to another type and raises an error when the value doesn't fit. The error
names the value and the target type, for example
`cannot cast '1.5' to Int32; use TRY_CAST to get NULL instead`. `TRY_CAST` returns `NULL` for such
values. Both return `NULL` for a `NULL` input, and both raise an error when the two types can't
convert at all.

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

Time zones are UTC or a fixed offset such as `+02:00`. A column in a named zone such as `Europe/Amsterdam`, which can
come from Parquet or Arrow data, casts to other zones, but a cast that needs its offset is an error naming the zone.
