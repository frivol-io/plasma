# Date and time functions

`EXTRACT(field FROM value)` takes one part of a `date` or a `timestamp`; `DATE_PART(field, value)` is the
same function under its other name. The result is a decimal, and null if the value is null.

```{doctest}
>>> import plasma as pm
>>> pm.sql("""
...     SELECT
...         CAST(extract(year FROM DATE '2024-02-29') AS integer)
...             AS year,
...         CAST(extract(week FROM DATE '2021-01-03') AS integer)
...             AS week,
...         CAST(extract(second
...             FROM TIMESTAMP '2024-02-29 10:30:15.5') AS text)
...             AS second,
...         CAST(date_part('year', DATE '2024-02-29') AS integer)
...             AS part
... """).to_arrow().to_pydict()
{'year': [2024], 'week': [53], 'second': ['15.500000'],
 'part': [2024]}
```

The field is a word or a string, in upper or lower case. It must be fixed when the query is written.

| Field | Result | Type |
|---|---|---|
| `century`, `decade`, `millennium` | 2000 is in century 20, decade 200 and millennium 2 | `decimal(12, 0)` |
| `year` | the year; 1 BC is `-1`, since there is no year 0 | `decimal(12, 0)` |
| `isoyear` | the year that the ISO 8601 week belongs to | `decimal(12, 0)` |
| `quarter`, `month`, `day` | from 1 | `decimal(2, 0)` |
| `week` | the ISO 8601 week, 1 to 53; weeks start on Monday, and week 1 has the first Thursday of the year | `decimal(2, 0)` |
| `dow` | the day of the week, 0 (Sunday) to 6 | `decimal(2, 0)` |
| `isodow` | the day of the week, 1 (Monday) to 7 | `decimal(2, 0)` |
| `doy` | the day of the year, 1 to 366 | `decimal(3, 0)` |
| `epoch` | the seconds since 1970-01-01 00:00:00 | `decimal(15, 0)` for a date, else see below |
| `julian` | the Julian day; a timestamp adds the part of the day that has passed | `decimal(10, 0)` for a date, `decimal(35, 20)` for a timestamp |
| `hour`, `minute` | only of a timestamp | `decimal(2, 0)` |
| `second` | the seconds with their fraction, only of a timestamp | `decimal(8, 6)` |
| `milliseconds` | the seconds times 1,000, only of a timestamp | `decimal(8, 3)` |
| `microseconds` | the seconds times 1,000,000, only of a timestamp | `decimal(8, 0)` |

The `epoch` of a timestamp has 6 digits after the point, and its type has room for every value of the
timestamp type: `decimal(19, 6)` for `timestamp(6)`. For `timestamp(9)`, `epoch`, `second`, `milliseconds`
and `microseconds` have three more digits after the point.

A condition such as `extract(year FROM day) = 2024` is checked on every row. To
[skip data](../user-guide/optimizing.md), compare the column itself.

## Shorter forms

These take a `date`, or a `timestamp` without time zone. Null gives null.

| Function | Result |
|---|---|
| `year(x)`, `quarter(x)`, `month(x)`, `week(x)`, `day(x)` | the same as `EXTRACT`, as an `integer` |
| `hour(x)`, `minute(x)`, `second(x)` | the same as `EXTRACT`, as an `integer`, only of a `timestamp`; `second` leaves out the fraction |
| `decade(x)`, `century(x)`, `millennium(x)`, `isoyear(x)`, `isodow(x)` | the same as `EXTRACT`, as an `integer` |
| `dayofmonth(x)`, `weekofyear(x)` | the same as `day(x)` and `week(x)` |
| `dayofweek(x)`, `weekday(x)` | the day of the week, 0 (Sunday) to 6, as an `integer` |
| `dayofyear(x)` | the day of the year, 1 to 366, as an `integer` |
| `yearweek(x)` | the ISO 8601 year and week as one `integer`, such as 202407 |
| `millisecond(x)`, `microsecond(x)` | the seconds times 1,000 or 1,000,000, rounded down, as an `integer`, only of a `timestamp` |
| `epoch(x)` | the seconds since 1970-01-01 00:00:00, as `double precision` |
| `epoch_ms(x)`, `epoch_us(x)`, `epoch_ns(x)` | the milliseconds, microseconds or nanoseconds since 1970-01-01 00:00:00, rounded to a whole number, as a `bigint` |
| `last_day(x)` | the last day of the month, as a `date` |
| `days_in_month(x)` | the number of days in the month, as an `integer` |
| `is_leap_year(x)` | whether the year has 366 days |

```{doctest}
>>> pm.sql("""
...     SELECT
...         year(d) AS year, month(d) AS month,
...         last_day(d) AS last, days_in_month(d) AS days,
...         is_leap_year(d) AS leap
...     FROM (VALUES (DATE '2024-02-10')) AS t(d)
... """).to_arrow().to_pylist()
[{'year': 2024, 'month': 2, 'last': datetime.date(2024, 2, 29),
  'days': 29, 'leap': True}]
```

PostgreSQL does not have these functions.

## DATE_TRUNC

`DATE_TRUNC(field, value)` cuts a `date` or a `timestamp` to the start of `field`, and returns a
`timestamp`: the same unit as the value, or microseconds for a `date`. Null gives null.

| Field | Cuts to |
|---|---|
| `millennium`, `century`, `decade` | the first of January of the period; 2024 is in millennium 3 (2001–3000), century 21 (1901–2000) and decade 2020–2029 |
| `year`, `quarter`, `month` | the first of the period |
| `week` | Monday of the ISO 8601 week |
| `day`, `hour`, `minute`, `second` | the start of the day, hour, minute or second |
| `milliseconds`, `microseconds` | the start of the millisecond or microsecond |

| Expression | Result |
|---|---|
| `date_trunc('month', DATE '2024-02-29')` | `2024-02-01 00:00:00` |
| `date_trunc('week', TIMESTAMP '2024-02-29 10:30:15')` | `2024-02-26 00:00:00` |
| `date_trunc('hour', TIMESTAMP '2024-02-29 10:30:15')` | `2024-02-29 10:00:00` |
| `date_trunc('second', TIMESTAMP '2024-02-28 23:59:59.5')` | `2024-02-28 23:59:59` |

```{doctest}
>>> pm.sql("""
...     SELECT
...         CAST(date_trunc('month', DATE '2024-02-29') AS text)
...             AS a,
...         CAST(date_trunc('week',
...             TIMESTAMP '2024-02-29 10:30:15') AS text) AS b,
...         CAST(date_trunc('hour',
...             TIMESTAMP '2024-02-29 10:30:15') AS text) AS c
... """).to_arrow().to_pydict()
{'a': ['2024-02-01 00:00:00'],
 'b': ['2024-02-26 00:00:00'],
 'c': ['2024-02-29 10:00:00']}
```

The field must be a word or a string, in upper or lower case, fixed when the query is written. Fields that
measure rather than cut, such as `epoch` and `dow`, are refused.

`date_bin(stride, source, origin)` bins a `date` or `timestamp` into `stride`, aligned with `origin`, and
returns a microsecond `timestamp`. The stride must be greater than zero. Null in, null out.

| Expression | Result |
|---|---|
| `date_bin(INTERVAL '15 minutes', TIMESTAMP '2024-02-29 10:30:15', TIMESTAMP '2024-02-29 10:07:30')` | `2024-02-29 10:22:30` |
| `date_bin(INTERVAL '1 day', DATE '2024-02-29', DATE '2024-01-01')` | `2024-02-29 00:00:00` |

```{doctest}
>>> pm.sql("""
...     SELECT CAST(date_bin(
...         INTERVAL '15 minutes',
...         TIMESTAMP '2024-02-29 10:30:15',
...         TIMESTAMP '2024-02-29 10:07:30'
...     ) AS text) AS v
... """).to_arrow().to_pydict()
{'v': ['2024-02-29 10:22:30']}
```

## DATE_DIFF

`date_diff(field, a, b)` counts the borders of `field` between `a` and `b`, as a `bigint`. It is negative when `b` is
earlier, and null when one of them is null. `datediff` is the same function. The values are dates or timestamps
without time zone, and the fields are those of `DATE_TRUNC`.

It counts borders, not full periods: from 23:59 to 00:00 is one day.

| Expression | Result |
|---|---|
| `date_diff('day', DATE '2024-02-01', DATE '2024-03-01')` | `29` |
| `date_diff('year', DATE '2023-12-31', DATE '2024-01-01')` | `1` |
| `date_diff('week', DATE '2024-01-07', DATE '2024-01-08')` | `1`, because weeks start on Monday |

```{doctest}
>>> pm.sql("""
...     SELECT
...         date_diff('month', DATE '2024-01-31',
...             DATE '2024-03-01') AS months,
...         date_diff('hour', TIMESTAMP '2024-01-01 10:59',
...             TIMESTAMP '2024-01-01 12:00') AS hours
... """).to_arrow().to_pydict()
{'months': [2], 'hours': [2]}
```

DuckDB counts weeks and centuries in another way: there, the last expression in the table is `0`.

## DATE_SUB

`date_sub(field, a, b)` counts the whole periods of `field` between `a` and `b`, where [`date_diff`](#date_diff) counts
borders. Use it for an age. `datesub` is the same function. The values, the fields and nulls work as in `date_diff`.

| Expression | `date_sub` | `date_diff` |
|---|---|---|
| `('year', DATE '2000-06-15', DATE '2024-06-14')` | `23` | `24` |
| `('month', DATE '2024-01-31', DATE '2024-02-29')` | `1` | `1` |
| `('hour', TIMESTAMP '2024-01-01 10:59', TIMESTAMP '2024-01-01 12:00')` | `1` | `2` |

If the last month is too short for the day of `a`, its last day completes the month, as in the second row. To take
time off a date, subtract an interval: `DATE '2024-01-31' - INTERVAL '1 day'`.

```{doctest}
>>> pm.sql("""
...     SELECT date_sub('year', DATE '2000-06-15',
...         DATE '2024-06-14') AS age
... """).to_arrow().to_pydict()
{'age': [23]}
```

## DATE_ADD

`date_add(value, interval)` is the same as `value + interval`: `date_add(DATE '2024-01-01', INTERVAL '1 day')` is the
`timestamp` `2024-01-02 00:00:00`. The value is a date or a timestamp, with or without time zone.

## STRFTIME

`strftime(value, format)` writes a `date` or a `timestamp` without time zone as text. In `format`, these codes stand
for a part of the value:

| Code | Part | Example |
|---|---|---|
| `%Y`, `%y` | the year, with four or two digits | `2024`, `24` |
| `%m`, `%d` | the month and the day of the month | `03`, `05` |
| `%e` | the day of the month with a space in front instead of a zero | ` 5` |
| `%B`, `%b` or `%h` | the name of the month, in full or in three letters | `March`, `Mar` |
| `%A`, `%a` | the name of the day, in full or in three letters | `Tuesday`, `Tue` |
| `%j` | the day of the year | `065` |
| `%H`, `%M`, `%S` | the hour from 0 to 23, the minute and the second | `16`, `07`, `09` |
| `%I`, `%p` | the hour from 1 to 12, and `AM` or `PM` | `04`, `PM` |
| `%f` | the microseconds | `250000` |
| `%G`, `%V` | the year and the number of the ISO 8601 week | `2024`, `10` |
| `%U`, `%W` | the week of the year, where the first Sunday or Monday starts week 1 | `09`, `10` |
| `%u`, `%w` | the day of the week, from 1 (Monday) to 7 or from 0 (Sunday) to 6 | `2`, `2` |
| `%F`, `%T` | the same as `%Y-%m-%d` and `%H:%M:%S` | `2024-03-05`, `16:07:09` |
| `%%` | a percent sign | `%` |

A minus sign leaves out the zeros in front of a number: `%-d` gives `5`. Any other code is an error.

`dayname(value)` and `monthname(value)` are the same as `%A` and `%B`.

```{doctest}
>>> pm.sql("""
...     SELECT
...         strftime(t, '%d/%m/%Y %H:%M') AS a,
...         strftime(t, '%-d %B') AS b,
...         dayname(t) AS c
...     FROM (VALUES (TIMESTAMP '2024-03-05 16:07:09')) AS v(t)
... """).to_arrow().to_pydict()
{'a': ['05/03/2024 16:07'], 'b': ['5 March'], 'c': ['Tuesday']}
```

## AT TIME ZONE

`value AT TIME ZONE zone` converts between a clock in a time zone and a point in time. Which way it goes
depends on the type of the value:

| Value | Result |
|---|---|
| `timestamp` | the `timestamp with time zone` at which the clock in `zone` shows the value |
| `timestamp with time zone` | the `timestamp` that the clock in `zone` shows at that point in time |
| `date`, or a string without a type | read as `timestamp with time zone`, with midnight UTC for a `date` |

`timezone(zone, value)` is the same function. The result has as many fraction digits as the value, and
null gives null.

```{doctest}
>>> pm.sql("""
...     SELECT
...         CAST(TIMESTAMP '2024-07-01 12:00'
...             AT TIME ZONE 'Europe/Amsterdam' AS text) AS point,
...         CAST(TIMESTAMP WITH TIME ZONE '2024-07-01 12:00+00'
...             AT TIME ZONE 'Europe/Amsterdam' AS text) AS clock
... """).to_arrow().to_pydict()
{'point': ['2024-07-01 10:00:00+00'],
 'clock': ['2024-07-01 14:00:00']}
```

To go from one zone to another, use it twice:

```{doctest}
>>> pm.sql("""
...     SELECT CAST(TIMESTAMP '2024-07-01 12:00'
...         AT TIME ZONE 'Europe/Amsterdam'
...         AT TIME ZONE 'America/New_York' AS text) AS new_york
... """).to_arrow().to_pydict()
{'new_york': ['2024-07-01 06:00:00']}
```

The zone must be fixed when the query is written. It is one of these:

- a name from the [IANA time zone database](https://www.iana.org/time-zones), such as `'Europe/Amsterdam'`,
  with the same capitals
- `'UTC'`
- an interval for a fixed offset: `INTERVAL '2 hours'` is two hours ahead of UTC

Plasma reads the database from `/usr/share/zoneinfo`. macOS has it. On a Linux image without it, install the
package `tzdata`.

When clocks change, one local time does not exist or happens twice. In Amsterdam in 2024:

| Local time | What happens | Point in time |
|---|---|---|
| `2024-03-31 02:30` | the clock skips it | the offset before the change counts: `2024-03-31 01:30:00+00` |
| `2024-10-27 02:30` | the clock shows it twice | the second time counts: `2024-10-27 01:30:00+00` |

`now()` is a `timestamp` in UTC, so give it its zone first:

```{doctest}
>>> pm.sql("""
...     SELECT now() AT TIME ZONE 'UTC'
...         AT TIME ZONE 'Asia/Tokyo'
...         = now() + INTERVAL '9 hours' AS nine_ahead
... """).to_arrow().to_pydict()
{'nine_ahead': [True]}
```

## Current date and time

`now()`, `current_timestamp` and `localtimestamp` are one value: the time when the statement started, as a
microsecond `timestamp`, the same everywhere in that statement. `current_date` and `today()` are that day as a
`date`, and `localtime` is the time of day as a `time(6)`. There is no session time zone, so all of them are in
UTC.

```{doctest}
>>> pm.sql("""
...     SELECT
...         pg_typeof(now()) AS a, pg_typeof(current_date) AS b,
...         pg_typeof(localtime) AS c,
...         date_trunc('day', now()) = current_date AS same_day
... """).to_arrow().to_pydict()
{'a': ['timestamp(6)'], 'b': ['date'], 'c': ['time(6)'],
 'same_day': [True]}
```

## make_date

`make_date(year, month, day)` is the `date` with these integers. It is null if one of them is. A negative year is
BC. A date that does not exist, such as February 30, is an error.

| Function | Result | Example | Gives |
|---|---|---|---|
| `make_date(year, month, day)` | the `date` with these numbers | `make_date(2024, 2, 29)` | `2024-02-29` |
| `make_time(hour, minute, second)` | the `time` with these numbers; the second may have a fraction | `make_time(13, 45, 30.5) = make_time(13, 45, 30.5)` | `true` |
| `make_timestamp(year, month, day, hour, minute, second)` | the `timestamp` with these numbers; the second may have a fraction | `make_timestamp(2024, 2, 29, 23, 59, 59.5)` | `2024-02-29 23:59:59.5` |
| `make_interval(years, months, weeks, days, hours, minutes, seconds)` | the `interval` with these numbers; missing trailing numbers are 0 and the second may have a fraction | `make_interval(0, 0, 1, 2, 3, 4, 5.5) = INTERVAL '9 days 03:04:05.5'` | `true` |
| `justify_days(x)`, `justify_hours(x)`, `justify_interval(x)` | `x` with whole days or hours moved into the bigger unit; an interval of microseconds already has that value, so these return `x` | `justify_days(INTERVAL '36' HOUR) = INTERVAL '1 day 12 hours'` | `true` |

Years and months are refused in `make_interval`, because their length in days varies; use weeks, days, hours,
minutes and seconds.

```{doctest}
>>> pm.sql("""
...     SELECT
...         CAST(make_date(2024, 2, 29) AS text) AS a,
...         CAST(make_timestamp(2024, 2, 29, 23, 59, 59.5) AS text)
...             AS b
... """).to_arrow().to_pydict()
{'a': ['2024-02-29'], 'b': ['2024-02-29 23:59:59.5']}
>>> pm.sql("""
...     SELECT
...         make_interval(0, 0, 1, 2, 3, 4, 5.5)
...             = INTERVAL '9 days 03:04:05.5' AS made,
...         justify_days(INTERVAL '36' HOUR)
...             = INTERVAL '1 day 12 hours' AS days,
...         justify_hours(INTERVAL '25' HOUR)
...             = INTERVAL '1 day 01:00:00' AS hours,
...         justify_interval(INTERVAL '25' HOUR + INTERVAL '30' DAY)
...             = INTERVAL '31 days 01:00:00' AS just
... """).to_arrow().to_pydict()
{'made': [True], 'days': [True], 'hours': [True], 'just': [True]}
```

## Timestamps from numbers

These turn a number since 1970-01-01 00:00:00 UTC into a timestamp. Null gives null.

| Function | Number of | Result | Example | Gives |
|---|---|---|---|---|
| `to_timestamp(x)` | seconds, with a fraction if you want | `timestamp with time zone` | `to_timestamp(0.5)` | `1970-01-01 00:00:00.5+00` |
| `epoch_ms(n)`, `make_timestamp_ms(n)` | milliseconds | `timestamp` | `epoch_ms(1700000000123)` | `2023-11-14 22:13:20.123` |
| `make_timestamp(n)` | microseconds | `timestamp` | `make_timestamp(1700000000000000)` | `2023-11-14 22:13:20` |

```{doctest}
>>> pm.sql("""
...     SELECT
...         CAST(epoch_ms(1700000000123) AS text) AS a,
...         CAST(make_timestamp(1700000000000000) AS text) AS b
... """).to_arrow().to_pylist()
[{'a': '2023-11-14 22:13:20.123', 'b': '2023-11-14 22:13:20'}]
```

## TO_DATE and TO_TIMESTAMP

`to_date(text, format)` turns a text into a `date`, and `to_timestamp(text, format)` into a `timestamp` with
microseconds. The format says what each part of the text means, as in PostgreSQL:

- Date: `YYYY`, `YY`, `MM`, `DD`. `YY` is 2000–2068 for 00–68 and 1969–1999 for 69–99.
- Time: `HH24`, `HH12`, `HH`, `MI`, `SS`, `MS`, `US`, `FF`, `AM`, `PM`.
- A space matches any whitespace. Every other character must be in the text as written.

You can write these in upper or lower case. Null gives null. A text that does not fit the format, or a date that
does not exist, is an error.

| Expression | Result |
|---|---|
| `to_date('2024-02-29', 'YYYY-MM-DD')` | `2024-02-29` |
| `to_date('29.02.2024', 'DD.MM.YYYY')` | `2024-02-29` |
| `to_date('24-02-29', 'YY-MM-DD')` | `2024-02-29` |
| `to_timestamp('2024-02-29 11:22:33 PM', 'YYYY-MM-DD HH12:MI:SS AM')` | `2024-02-29 23:22:33` |
| `to_timestamp('2024-02-29 23:59:59.5', 'YYYY-MM-DD HH24:MI:SS.FF')` | `2024-02-29 23:59:59.5` |

```{doctest}
>>> pm.sql("""
...     SELECT
...         CAST(to_date('29.02.2024', 'DD.MM.YYYY') AS text) AS a,
...         CAST(to_date('24-02-29', 'YY-MM-DD') AS text) AS b,
...         CAST(to_timestamp('2024-02-29 11:22:33 PM',
...             'YYYY-MM-DD HH12:MI:SS AM') AS text) AS c
... """).to_arrow().to_pydict()
{'a': ['2024-02-29'],
 'b': ['2024-02-29'],
 'c': ['2024-02-29 23:22:33']}
```

## STRPTIME and TRY_STRPTIME

`strptime(text, format)` reads a text as a `timestamp` with microseconds. It is the reverse of
[`strftime`](#strftime) and has the same codes, apart from the weeks and the numbers for a weekday: `%G`, `%V`, `%U`,
`%W`, `%u` and `%w`. For a date, cast the result to `date`.

If a text does not fit the format, or the date does not exist, `strptime` is an error and `try_strptime` gives null:

```{doctest}
>>> pm.sql("""
...     SELECT
...         CAST(strptime('5 March 2024 4:07 PM',
...             '%d %B %Y %I:%M %p') AS text) AS a,
...         CAST(CAST(try_strptime('05/03/24', '%d/%m/%y')
...             AS date) AS text) AS b,
...         try_strptime('30/02/24', '%d/%m/%y') AS c
... """).to_arrow().to_pydict()
{'a': ['2024-03-05 16:07:00'], 'b': ['2024-03-05'], 'c': [None]}
```

- A number can have fewer digits than the code writes: `%m` reads `3` and `03`.
- `%y` is 2000–2068 for 00–68 and 1969–1999 for 69–99.
- Names can be in upper or lower case. The name of a weekday must be one, but it is not compared with the date.
- A space in the format matches one or more spaces, tabs or line ends. Spaces around the text do not matter.
- Parts that the format does not have are those of `1900-01-01 00:00:00`.
- Null gives null. A format with an unknown code is an error for both functions.

## Differences from PostgreSQL

The values are those of PostgreSQL 16. The differences are:

- PostgreSQL returns `numeric`, which has no fixed number of digits. The number of digits after the point is
  the same, except that `julian` of a timestamp always has 20 here.
- PostgreSQL also accepts other spellings of the fields, such as `years` and `yr`.
- `time` and `timestamp with time zone` do not work yet in literals and casts: `TIME '08:30:00'`
  and casting a `time` to `text` are errors. Use `make_time` and `INTERVAL '...'` instead. An
  `interval` casts to `text` the way PostgreSQL prints it, and text casts back to an `interval`;
  neither do the fields `timezone`, `timezone_hour` and `timezone_minute`.
- `AT TIME ZONE` refuses offsets in text, such as `'+02:00'`, where PostgreSQL reads the sign the other way
  round, as two hours behind UTC. It also refuses `CET`, `EET`, `EST`, `HST`, `MET`, `MST` and `WET`, which have
  one fixed offset in PostgreSQL. Other abbreviations, a zone that is not constant and `AT LOCAL` do not work.
- As a zone, `INTERVAL '1 day'` is 24 hours ahead of UTC. PostgreSQL refuses an interval with days.
- `now() AT TIME ZONE zone` is the point in time at which the clock in `zone` shows the time in UTC, because
  `now()` has no time zone here. PostgreSQL returns what the clock in `zone` shows now.
- `date_trunc` of a `date` returns a microsecond `timestamp`. PostgreSQL returns a `timestamp with time zone`.
- `now()`, `current_timestamp` and `localtimestamp` return `timestamp(6)` without a time zone, where PostgreSQL
  returns `timestamp with time zone` for `now()` and `current_timestamp`, and all clock values are in UTC because
  there is no session time zone. `current_time` is not supported.
- `to_date`/`to_timestamp` support the tokens listed above, not the full PostgreSQL set (no month names, `FX`,
  `TM`, `BC`/`AD`, ...). Fields the pattern does not mention default to 1970-01-01 and 00:00:00; PostgreSQL uses
  the current date for the missing fields.
