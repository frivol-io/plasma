# Intervals and date arithmetic

SQL `INTERVAL` literals work in `pm.sql`: `INTERVAL '1 day'`, `INTERVAL '1' DAY` and
`INTERVAL '1 day 02:03:04.5'` all name a length of time. An interval prints back the way PostgreSQL
prints it, and casting text to `interval` reads that text back:

```{doctest}
>>> import plasma as pm
>>> pm.sql("""
...     SELECT CAST(INTERVAL '1 day 02:03:04.5' AS text) AS printed,
...            CAST(CAST('1 day 02:03:04.5' AS interval) = INTERVAL '1 day 02:03:04.5' AS text) AS roundtrip
... """).to_arrow().to_pydict()
{'printed': ['1 day 02:03:04.5'], 'roundtrip': ['true']}
```

## Arithmetic with dates and timestamps

A `date` or `timestamp` plus or minus an `interval` is a `timestamp`; the difference of two
timestamps is an `interval`; a `date` minus a `date` is a number of days; an interval times or
divided by a number is an interval:

```{doctest}
>>> pm.sql("""
...     SELECT CAST(TIMESTAMP '2024-01-31 12:00:00' + INTERVAL '1 day' AS text) AS moved,
...            CAST(DATE '2024-01-31' + INTERVAL '1' DAY AS text) AS date_plus,
...            CAST(DATE '2024-01-31' - DATE '2024-01-01' AS integer) AS date_minus_date,
...            CAST(TIMESTAMP '2024-01-02 00:00:00' - TIMESTAMP '2024-01-01 00:00:00' = INTERVAL '1' DAY AS text) AS one_day,
...            CAST(INTERVAL '3 hours' * 2 AS text) AS scaled,
...            CAST(INTERVAL '90 minutes' / 3 AS text) AS divided
... """).to_arrow().to_pydict()
{'moved': ['2024-02-01 12:00:00'], 'date_plus': ['2024-02-01 00:00:00'], 'date_minus_date': [30], 'one_day': ['true'], 'scaled': ['06:00:00'], 'divided': ['00:30:00']}
```

The full table of what combines with what is in
[data types](../sql/data-types.md#dates-and-times); `date_trunc` and `date_bin` cut and bin dates
and timestamps by an interval in [date and time functions](../sql/date-functions.md).

## Months and years are refused (for now)

An interval of months or years has no fixed length in days, so M1 refuses them; use days and the
clock:

```{doctest}
>>> pm.sql("SELECT INTERVAL '2' MONTH")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: intervals of months and years are not supported yet, because their length in days varies; use DAY
```

The same holds for the month and year arguments of `make_interval`.

## Building and normalizing intervals

`make_interval(years, months, weeks, days, hours, minutes, seconds)` builds an interval from
numbers — missing trailing numbers are 0, and the seconds may have a fraction — and
`justify_days` / `justify_hours` / `justify_interval` move whole days or hours into the bigger unit:

```{doctest}
>>> pm.sql("""
...     SELECT CAST(make_interval(0, 0, 1, 2, 3, 4, 5.5) = INTERVAL '9 days 03:04:05.5' AS text) AS made,
...            CAST(justify_days(INTERVAL '36' HOUR) = INTERVAL '1 day 12 hours' AS text) AS just_days,
...            CAST(justify_interval(INTERVAL '25' HOUR + INTERVAL '30' DAY) AS text) AS justified
... """).to_arrow().to_pydict()
{'made': ['true'], 'just_days': ['true'], 'justified': ['31 days 01:00:00']}
```

## In the dataframe API

Expressions have no interval: `pm.lit` takes null, bool, int, float and text only, and
`expr.cast(...)` has no `interval` target. Do interval arithmetic in SQL with `pm.sql`.
