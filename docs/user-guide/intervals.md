# Intervals and date arithmetic

An interval is a length of time. In SQL, write `INTERVAL '1 day'`, `INTERVAL '1' DAY` or
`INTERVAL '1 day 02:03:04.5'`.

## Calculate with dates and times

| Calculation | Result |
|---|---|
| `date` or `timestamp` `+` or `-` `interval` | `timestamp` |
| `timestamp - timestamp` | `interval` |
| `date - date` | a number of days |
| `interval` `*` or `/` a number | `interval` |

```{doctest}
>>> import plasma as pm
>>> pm.sql("""
...     SELECT
...         CAST(DATE '2024-01-31' + INTERVAL '1' DAY AS text)
...             AS next_day,
...         DATE '2024-01-31' - DATE '2024-01-01' AS days,
...         CAST(INTERVAL '3 hours' * 2 AS text) AS twice,
...         CAST(INTERVAL '90 minutes' / 3 AS text) AS third
... """).to_arrow().to_pydict()
{'next_day': ['2024-02-01 00:00:00'],
 'days': [30],
 'twice': ['06:00:00'],
 'third': ['00:30:00']}
```

The examples cast to `text` to show the value the way PostgreSQL prints it.
[Data types](../sql/data-types.md#dates-and-times) lists every combination. To round a time down to the hour,
day or any interval, use `date_trunc` and `date_bin` from
[date and time functions](../sql/date-functions.md).

## Months and years

These do not work yet, because their length in days varies. Use days:

```{doctest}
>>> pm.sql("SELECT INTERVAL '2' MONTH")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: intervals of months and years are not
    supported yet, because their length in days varies; use DAY
```

## Make an interval from numbers

`make_interval(years, months, weeks, days, hours, minutes, seconds)` takes numbers. You can leave out the last
ones. Years and months must be 0.

`justify_days`, `justify_hours` and `justify_interval` turn 24 hours into a day:

```{doctest}
>>> pm.sql("""
...     SELECT
...         CAST(make_interval(0, 0, 1, 2, 3) AS text) AS made,
...         CAST(justify_hours(INTERVAL '36' HOUR) AS text)
...             AS justified
... """).to_arrow().to_pydict()
{'made': ['9 days 03:00:00'], 'justified': ['1 day 12:00:00']}
```

## With dataframes

Dataframe expressions have no intervals yet. Use `pm.sql` for this.
