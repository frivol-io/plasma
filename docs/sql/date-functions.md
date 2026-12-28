# Date and time functions

:::{note}
Status: Plasma checks and plans calls to `EXTRACT`, but cannot run SQL yet.
:::

`EXTRACT(field FROM value)` takes one part of a `date` or a `timestamp`. The result is a decimal, and null if
the value is null.

| Expression | Result |
|---|---|
| `extract(year FROM DATE '2024-02-29')` | `2024` |
| `extract(second FROM TIMESTAMP '2024-02-29 10:30:15.5')` | `15.500000` |
| `extract(week FROM DATE '2021-01-03')` | `53` |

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

## Differences from PostgreSQL

The values are those of PostgreSQL 16. The differences are:

- PostgreSQL returns `numeric`, which has no fixed number of digits. The number of digits after the point is
  the same, except that `julian` of a timestamp always has 20 here.
- PostgreSQL also accepts other spellings of the fields, such as `years` and `yr`.
- `time`, `interval` and `timestamp with time zone` do not work yet, and neither do the fields `timezone`,
  `timezone_hour` and `timezone_minute`.
