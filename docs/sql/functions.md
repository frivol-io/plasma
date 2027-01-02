# Functions

Arguments are converted if an [implicit cast](data-types.md#casts) exists. A function that is not
listed here gives an error that suggests one:

```{doctest}
>>> import plasma as pm
>>> pm.sql("SELECT nosuchfn(1)")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: function nosuchfn does not exist; it may
    not be supported yet
```

The families: [aggregates](#aggregate-functions) below, then
[math](math-functions.md), [string and bytea](string-functions.md),
[date and time](date-functions.md), [window](window-functions.md), and the general scalar functions
below. Every function Plasma runs has an entry on one of those pages, with an example that runs as a
doctest.

## Aggregate functions

| Function | Input | Result | Null if |
|---|---|---|---|
| `count(*)` | | `bigint` | never |
| `count(x)` | any type | `bigint` | never |
| `count_if(x)`, `countif(x)` | `boolean`; counts the rows where `x` is true | `bigint` | never |
| `sum(x)` | signed integers | `bigint` | every input is null |
| | unsigned integers | `ubigint` | |
| | `real`, `double precision` | `double precision` | |
| | `decimal(p, s)` | `decimal(38, s)` | |
| `avg(x)` | integers, `real`, `double precision` | `double precision` | every input is null |
| | `decimal(p, s)` | the type of `sum(x) / count(x)`: `decimal(38, max(s, 6))` | |
| `min(x)`, `max(x)` | any type but `boolean` | the type of `x` | every input is null |
| `any_value(x [ORDER BY y, ...])` | any type | the type of `x`, from any row, or from the first row that has `x` with `ORDER BY` | every input is null |
| `first(x ORDER BY y, ...)`, `last(x ORDER BY y, ...)` | any type | the type of `x`, from the first or last row | `x` of that row is null |
| `arg_max(x, y)`, `arg_min(x, y)` | any type, and any type to compare by | the type of `x`, from the row with the largest or smallest `y` | no row has both `x` and `y` |
| `bool_and(x)`, `every(x)` | `boolean` | `boolean`: whether every input is true | every input is null |
| `bool_or(x)` | `boolean` | `boolean`: whether any input is true | every input is null |
| `bit_and(x)`, `bit_or(x)`, `bit_xor(x)` | any integer | the type of `x` | every input is null |
| `product(x)` | any number | `double precision` | every input is null |
| `geometric_mean(x)` | numbers above 0 | `double precision` | every input is null |
| `weighted_avg(x, w)` | a number, and its weight | `double precision`: `sum(x * w) / sum(w)` over the rows that have `x` | every input is null, or the weights add up to 0 |
| `median(x)` | any number | `double precision` | every input is null |
| `mad(x)` | any number | `double precision`: the median of the distances to the median | every input is null |
| `mode(x)`, `mode() WITHIN GROUP (ORDER BY x)` | any type | the type of `x` | every input is null |
| `percentile_cont(p) WITHIN GROUP (ORDER BY x)`, `quantile_cont(x, p)` | any number, and a constant from 0 to 1 | `double precision` | every input is null |
| `percentile_disc(p) WITHIN GROUP (ORDER BY x)`, `quantile_disc(x, p)` | any type, and a constant from 0 to 1 | the type of `x` | every input is null |
| `string_agg(x, separator [ORDER BY y, ...])` | text, and a constant text | `text` | every input is null |
| `var(x)`, `variance(x)`, `var_samp(x)` | any number | `double precision` | fewer than two inputs |
| `var_pop(x)` | any number | `double precision` | every input is null |
| `stddev(x)`, `stddev_samp(x)` | any number | `double precision` | fewer than two inputs |
| `stddev_pop(x)` | any number | `double precision` | every input is null |
| `sem(x)` | any number | `double precision`: the standard error of the mean, `stddev_pop(x) / sqrt(count(x))` | every input is null |
| `skewness(x)` | any number | `double precision`: how far the values lean to one side, 0 if they are even | fewer than three inputs, or all are the same |
| `kurtosis(x)` | any number | `double precision`: how heavy the tails are compared with a normal distribution, which has 0; for a sample | fewer than four inputs, or all are the same |
| `kurtosis_pop(x)` | any number | the same, for all values instead of a sample | fewer than two inputs, or all are the same |
| `entropy(x)` | any type | `double precision`: how evenly the rows are spread over the values, in bits; 0 if all are the same | every input is null |
| `corr(x, y)` | two numbers | `double precision` | fewer than two paired rows, or zero variance in either input |
| `covar_pop(x, y)` | two numbers | `double precision` | no paired rows |
| `covar_samp(x, y)` | two numbers | `double precision` | fewer than two paired rows |

```{doctest}
>>> import pyarrow as pa
>>> items = pa.table({"kind": ["a", "b", "a"], "price": [10, 5, 7]})
>>> pm.sql("""
...     SELECT
...         count(*) AS n, count(price) AS prices,
...         sum(price) AS total, avg(price) AS mean,
...         min(price) AS lo, max(price) AS hi
...     FROM items
... """).to_arrow().to_pydict()
{'n': [3],
 'prices': [3],
 'total': [22],
 'mean': [7.333333333333333],
 'lo': [5],
 'hi': [10]}
>>> pm.sql("""
...     SELECT count(DISTINCT kind) AS kinds
...     FROM items
... """).to_arrow().to_pydict()
{'kinds': [2]}
```

`bool_and` and `bool_or` check a condition for a whole group:

```{doctest}
>>> pm.sql("""
...     SELECT kind, bool_and(price > 6) AS all_above_6,
...            bool_or(price > 8) AS any_above_8
...     FROM items
...     GROUP BY kind
...     ORDER BY kind
... """).to_arrow().to_pydict()
{'kind': ['a', 'b'], 'all_above_6': [True, False], 'any_above_8': [True, False]}
```

`bit_or` joins flags that are stored as bits, and `product` multiplies, for example growth rates:

```{doctest}
>>> years = pa.table({"flags": [1, 4, 1], "growth": [1.5, 2.0, 0.5]})
>>> pm.sql("""
...     SELECT bit_or(flags) AS flags, product(growth) AS growth
...     FROM years
... """).to_arrow().to_pydict()
{'flags': [5], 'growth': [1.5]}
```

`quantile_cont(x, 0.9)` is the value that 90% of the rows are at or below. If that falls between two rows, the
result lies on the line from one to the other. `percentile_cont` is the same function, written as in the SQL
standard:

```{doctest}
>>> waits = pa.table({"ms": [10, 20, 30, 40, 200]})
>>> pm.sql("""
...     SELECT quantile_cont(ms, 0.9) AS p90,
...            percentile_cont(0.5) WITHIN GROUP (ORDER BY ms) AS p50
...     FROM waits
... """).to_arrow().to_pydict()
{'p90': [136.0], 'p50': [30.0]}
```

`quantile_disc` and `percentile_disc` always give a value that one of the rows has. They take any type, such as text and
dates:

```{doctest}
>>> pm.sql("""
...     SELECT quantile_disc(ms, 0.9) AS p90,
...            percentile_disc(0.5) WITHIN GROUP (ORDER BY ms) AS p50
...     FROM waits
... """).to_arrow().to_pydict()
{'p90': [200], 'p50': [30]}
```

`mode` is the value that occurs most often. If several do, it is the smallest of them:

```{doctest}
>>> pm.sql("""
...     SELECT mode(size) AS size
...     FROM (VALUES ('M'), ('S'), ('M'), ('L'), ('S')) AS orders(size)
... """).to_arrow().to_pydict()
{'size': ['M']}
```

`arg_max(x, y)` gives the `x` of the row with the largest `y`, and `arg_min` of the row with the smallest. Rows where `x`
or `y` is null don't count. If several rows have the same `y`, it can be any of them. `max_by` and `argmax` are the same
as `arg_max`, and `min_by` and `argmin` the same as `arg_min`:

```{doctest}
>>> pm.sql("""
...     SELECT
...         arg_max(name, born) AS youngest,
...         arg_min(name, born) AS oldest
...     FROM (VALUES ('Ada', 1815), ('Alan', 1912), ('Grace', 1906))
...         AS people(name, born)
... """).to_arrow().to_pydict()
{'youngest': ['Alan'], 'oldest': ['Ada']}
```

`string_agg` puts texts together with a separator between them. `ORDER BY` sets their order, and takes the same
`DESC` and `NULLS LAST` as the `ORDER BY` of a query. Without it the order can differ each time:

```{doctest}
>>> pm.sql("""
...     SELECT string_agg(name, ', ' ORDER BY born DESC) AS names
...     FROM (VALUES ('Ada', 1815), ('Alan', 1912), ('Grace', 1906))
...         AS people(name, born)
... """).to_arrow().to_pydict()
{'names': ['Alan, Grace, Ada']}
```

`group_concat` and `listagg` are the same as `string_agg`, but use a comma if you leave out the separator. `listagg` also
takes its order from `WITHIN GROUP (ORDER BY ...)`.

`first(x ORDER BY y)` gives the `x` of the first row in that order, and `last` of the last row. Both can be null.
`any_value(x ORDER BY y)` skips the rows where `x` is null:

```{doctest}
>>> pm.sql("""
...     SELECT
...         first(price ORDER BY day) AS first,
...         last(price ORDER BY day) AS last,
...         any_value(price ORDER BY day DESC) AS last_known
...     FROM (VALUES (1, 20), (2, 25), (3, NULL)) AS t(day, price)
... """).to_arrow().to_pydict()
{'first': [20], 'last': [None], 'last_known': [25]}
```

The statistical aggregates take any number and return `double precision`. `var` and `stddev`
are the sample versions; `var_samp`, `var_pop`, `stddev_samp` and `stddev_pop` spell it out.
`median` of an even number of rows is the mean of the middle two. `corr`, `covar_pop` and `covar_samp` use the rows
where neither side is null:

```{doctest}
>>> nums = pa.table({"v": [1, 2, 3, 4]})
>>> pm.sql("""
...     SELECT median(v) AS med, var(v) AS var, var_pop(v) AS vp,
...            stddev(v) AS sd, stddev_pop(v) AS sdp
...     FROM nums
... """).to_arrow().to_pydict()
{'med': [2.5], 'var': [1.6666666666666667], 'vp': [1.25],
 'sd': [1.2909944487358056], 'sdp': [1.118033988749895]}
>>> pm.sql("""
...     SELECT corr(a, b) AS c
...     FROM (VALUES (1, 1), (2, 2), (3, 3)) AS t(a, b)
... """).to_arrow().to_pydict()
{'c': [1.0]}
```

Two values that are as common as each other have an `entropy` of 1 bit, and four of them 2 bits. `mad` shows how far
the values are apart, like `stddev`, but a few values that are far away hardly change it:

```{doctest}
>>> pm.sql("""
...     SELECT entropy(team) AS bits, mad(score) AS mad,
...            stddev(score) AS sd
...     FROM (VALUES ('a', 1), ('b', 2), ('a', 3), ('b', 99))
...         AS t(team, score)
... """).to_arrow().to_pydict()
{'bits': [1.0], 'mad': [1.0], 'sd': [48.50687236533259]}
```

As in PostgreSQL, `var_samp` and `stddev_samp` of a single row are null, `var_pop` and
`stddev_pop` of a single row are 0, and `corr` is null when either input has zero variance:

```{doctest}
>>> pm.sql("""
...     SELECT var_samp(v) AS vs, var_pop(v) AS vp, corr(v, v) AS c
...     FROM (VALUES (7)) AS t(v)
... """).to_arrow().to_pydict()
{'vs': [None], 'vp': [0.0], 'c': [None]}
```

They skip nulls. Over no rows, `count` is 0 and the others are null:

```{doctest}
>>> pm.sql("""
...     SELECT count(*) AS n, sum(price) AS total
...     FROM items
...     WHERE price > 100
... """).to_arrow().to_pydict()
{'n': [0], 'total': [None]}
>>> pm.sql("""
...     SELECT min(price) AS lo
...     FROM items
...     WHERE price > 100
... """).to_arrow().to_pydict()
{'lo': [None]}
```

`DISTINCT` uses each value once:

```{doctest}
>>> pm.sql("""
...     SELECT sum(DISTINCT x) AS total,
...         string_agg(DISTINCT t, ', ') AS names
...     FROM (VALUES (2, 'b'), (2, 'a'), (5, 'b')) AS v(x, t)
... """).to_arrow().to_pydict()
{'total': [7], 'names': ['a, b']}
```

`string_agg(DISTINCT x, ...)` sorts the texts. It takes only `x` itself after `ORDER BY`, for example to sort them
descending.

`FILTER (WHERE condition)` after an aggregate uses only the rows for which the condition is true. Each aggregate can
have its own:

```{doctest}
>>> pm.sql("""
...     SELECT
...         count(*) AS n,
...         count(*) FILTER (WHERE price > 6) AS above_6,
...         sum(price) FILTER (WHERE kind = 'a') AS total_a
...     FROM items
... """).to_arrow().to_pydict()
{'n': [3], 'above_6': [2], 'total_a': [17]}
```

A group stays in the result if none of its rows meet the condition. Its `count` is then 0 and its other aggregates are
null.

With `OVER` they are [window functions](window-functions.md).

Aggregates cannot be nested, and can only be used in `SELECT`, `HAVING` and `ORDER BY`. `min` and
`max` refuse `boolean`:

```{doctest}
>>> pm.sql("SELECT min(x) FROM (VALUES (true), (false)) AS t(x)")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: min takes one number, text, bytea, date or
    time, not boolean; change the arguments, or convert them with
    CAST(... AS type)
```

The functions that only work with `OVER`, such as `rank` and `lag`, are on the page about
[window functions](window-functions.md#functions).

## Linear regression

These fit the line `y = slope * x + intercept` through the rows that have both `y` and `x`. They take two
numbers, `y` first, and work with `GROUP BY`, `FILTER` and `OVER`, but not with `DISTINCT`. All but
`regr_count` return `double precision`, and null when no row has both values.

| Function | Result |
|---|---|
| `regr_slope(y, x)`, `regr_intercept(y, x)` | the slope and the intercept of the line; null if every `x` is the same |
| `regr_r2(y, x)` | how well the line fits, from 0 to 1: the square of `corr(y, x)`; 1 if every `y` is the same, and null if every `x` is |
| `regr_count(y, x)` | the number of rows that have both values, as a `bigint` |
| `regr_avgx(y, x)`, `regr_avgy(y, x)` | the average of `x` and of `y` |
| `regr_sxx(y, x)`, `regr_syy(y, x)` | the sum of the squared distances of `x` and of `y` to their average |
| `regr_sxy(y, x)` | the sum of the products of those distances |

```{doctest}
>>> pm.sql("""
...     SELECT
...         regr_slope(y, x) AS slope,
...         regr_intercept(y, x) AS intercept,
...         regr_r2(y, x) AS r2, regr_count(y, x) AS n
...     FROM (VALUES (1, 3), (2, 5), (3, 7), (4, NULL)) AS t(x, y)
... """).to_arrow().to_pydict()
{'slope': [2.0], 'intercept': [1.0], 'r2': [1.0], 'n': [3]}
```

## Other names

Some functions also have the name that they have in DuckDB. Both names do the same.

| Name | Same as |
|---|---|
| `mean` | `avg` |
| `max_by`, `argmax` | `arg_max` |
| `min_by`, `argmin` | `arg_min` |
| `geomean` | `geometric_mean` |
| `wavg` | `weighted_avg` |
| `group_concat`, `listagg` | `string_agg` |
| `len` | `length` |
| `strlen` | `octet_length` |
| `substr` | `substring` |
| `ucase`, `lcase` | `upper`, `lower` |
| `prefix`, `suffix` | `starts_with`, `ends_with` |
| `mismatches` | `hamming` |
| `editdist3` | `levenshtein` |
| `regexp_matches` | `regexp_like` |
| `base64` | `to_base64` |
| `countif` | `count_if` |
| `roundbankers` | `round_even` |
| `datepart`, `datetrunc`, `datediff`, `datesub` | `date_part`, `date_trunc`, `date_diff`, `date_sub` |
| `greatest_common_divisor`, `least_common_multiple` | `gcd`, `lcm` |
| `typeof` | `pg_typeof` |

```{doctest}
>>> pm.sql("""
...     SELECT
...         mean(price) AS mean,
...         count_if(price > 5) AS above,
...         substr('plasma', 2, 3) AS part,
...         len('plasma') AS length
...     FROM items
... """).to_arrow().to_pydict()
{'mean': [7.333333333333333], 'above': [2], 'part': ['las'],
 'length': [6]}
```

An error message uses the name in the right column.

## Other functions

| Function | Result | Null if |
|---|---|---|
| `coalesce(x, ...)` | the first value that is not null | every input is null |
| `fill_null(a, b)`, `ifnull(a, b)` | the same as `coalesce(a, b)` | both are null |
| `if(c, a, b)` | `a` where `c` is true, otherwise `b`, also where `c` is null | the value it picks is null |
| `fill_nan(a, b)` | `b` where `a` is NaN, otherwise `a`; nulls stay null | `a` is null |
| `clip(x, lo, hi)` | `x` clamped into `[lo, hi]` | `x` is null |
| `is_between(x, lo, hi)` | the same as `x BETWEEN lo AND hi` | any of the three is null |
| `is_in(x, a, ...)` | the same as `x IN (a, ...)` | as `IN` gives |
| `now()`, `current_timestamp`, `localtimestamp` | the time the statement started, as a `timestamp`; see [current date and time](date-functions.md#current-date-and-time) | never |
| `create_sort_key(x, order, ...)` | a `bytea` that sorts like `x`; `order` is `'ASC NULLS FIRST'`, `'ASC NULLS LAST'`, `'DESC NULLS FIRST'` or `'DESC NULLS LAST'` | never |
| `current_date` | the day the statement started, as a `date` | never |
| `localtime` | the time of day the statement started, as a `time` | never |
| `extract(field FROM value)` | one part of a [date or timestamp](date-functions.md), as a decimal | the value is null |
| `greatest(x, ...)`, `least(x, ...)` | the largest or smallest value; nulls are skipped | every input is null |
| `length(text)` | the number of characters, as `integer` | the input is null |
| `lower(text)`, `upper(text)` | the text in lower or upper case | the input is null |
| `nullif(a, b)` | null when `a = b`, otherwise `a` | `a` is null, or `a = b` |
| `pg_typeof(x)` | the name of `x`'s type, such as `integer` or `text`; the argument is not evaluated | never |
| `substring(text, start [, length])` | the characters from position `start`, counting from 1; also written `substring(text FROM start FOR length)` | any input is null |
| `strptime(text, format)`, `try_strptime(text, format)` | the [timestamp](date-functions.md#strptime-and-try_strptime) that the codes in the format describe; `try_strptime` is null if the text does not fit | any input is null |
| `to_date(text, format)`, `to_timestamp(text, format)` | the [date or timestamp](date-functions.md#to_date-and-to_timestamp) that the format pattern describes | any input is null |
| `trim(text)` | the text without spaces at both ends | the input is null |

```{doctest}
>>> pm.sql("""
...     SELECT
...         coalesce(NULL, 'x') AS v, greatest(1, 2, 3) AS g,
...         least(1, 2, 3) AS l, nullif(1, 1) AS a,
...         nullif(1, 2) AS b
... """).to_arrow().to_pydict()
{'v': ['x'], 'g': [3], 'l': [1], 'a': [None], 'b': [1]}
>>> pm.sql("""
...     SELECT
...         fill_null(NULL, 7) AS a,
...         fill_nan(CAST('NaN' AS double precision), 0) AS b,
...         clip(5, 0, 2) AS c, clip(-3, 0, 2) AS d,
...         is_between(5, 1, 10) AS e, is_in(2, 1, 2, 3) AS f
... """).to_arrow().to_pydict()
{'a': [7], 'b': [0.0], 'c': [2], 'd': [0], 'e': [True], 'f': [True]}
>>> pm.sql("""
...     SELECT
...         pg_typeof(1) AS a, pg_typeof(1.5) AS b,
...         pg_typeof('x') AS c, pg_typeof(10000000000) AS d
... """).to_arrow().to_pydict()
{'a': ['integer'], 'b': ['decimal(2, 1)'], 'c': ['unknown'],
 'd': ['bigint']}
```

`coalesce`, `greatest` and `least` return the [common type](data-types.md#common-type) of their
arguments. `start` and `length` are `integer`.

## Differences from PostgreSQL

- `ORDER BY` inside a call works in `string_agg`, `any_value`, `first` and `last` only. The separator of `string_agg` has to be a constant, and it does not take `bytea`.
- `first`, `last`, `group_concat` and `listagg` are additions. DuckDB also has `first` and `last` without `ORDER BY`. Here
  they need one, because rows have no order of their own.
- `arg_max`, `arg_min` and their other names are additions.
- `quantile_cont(x, p)` and `mode(x)` are additions; PostgreSQL only has the forms with `WITHIN GROUP`.
- `quantile_disc(x, p)` is an addition too, and `percentile_disc` does not take `DESC` yet.
- `mode() WITHIN GROUP` does not take `DESC`, which in PostgreSQL gives the largest of the most common values.
- The fraction of `percentile_cont` and `percentile_disc` has to be one constant. PostgreSQL also takes null, which gives null, and an array.
- `sum(bigint)` is `bigint`, and a sum that does not fit is an error. PostgreSQL returns `numeric`.
- `avg` of integers is `double precision`. PostgreSQL returns `numeric`.
- `median`, `var`, `stddev` and `corr` return `double precision` for every input; PostgreSQL returns `numeric` for exact numeric inputs.
- `product`, `entropy`, `mad` and `sem` are additions; PostgreSQL does not have them. DuckDB gives 0 for the `entropy`
  of no values. Its `mad` keeps the type of a `decimal` and also takes dates and times.
- `sum(real)` is `double precision`. PostgreSQL returns `real`.
- `sum` and `avg` do not take intervals or times yet.
- `min` and `max` also take `bytea`, which PostgreSQL 16 refuses.
- `length` does not take `bytea`, and `substring` with a regular-expression pattern is
  `regexp_substr` here; PostgreSQL reads a quoted second argument as a pattern too.
- `DISTINCT` does not work in `corr` and `covar_pop`/`covar_samp`. PostgreSQL has it for
  every aggregate. With `OVER` it is the other way around: PostgreSQL has no `DISTINCT` there.
