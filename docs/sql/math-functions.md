# Math functions

Numbers are `smallint`, `integer`, `bigint`, their unsigned versions, `real`, `double precision` and
`decimal`. A null argument gives null. Results follow PostgreSQL 16.

| Function | Result |
|---|---|
| `abs(x)` | the absolute value, of the type of `x` |
| `sign(x)` | -1, 0 or 1, of the type of `x`, or `decimal(1,0)` for a `decimal` |
| `ceil(x)`, `floor(x)`, `trunc(x)` | `x` rounded up, down or towards zero, as a `decimal` if `x` is one, or else as `double precision` |
| `trunc(x, digits)` | `x` cut off at `digits` decimal places, towards zero, as a `decimal` if `x` is one or is an integer, or else as `double precision` |
| `gcd(a, b)`, `lcm(a, b)` | the greatest common divisor, or the least common multiple, of two integers, as `bigint` |
| `round(x)` | `x` rounded to the nearest whole number, as a `decimal` if `x` is one, or else as `double precision` |
| `round(x, digits)` | `x` rounded to `digits` decimal places, as a `decimal` if `x` is one or is an integer, or else as `double precision` |
| `round_even(x, digits)` | the same, but a half goes to the nearest even digit: `round_even(0.125, 2)` is `0.12` |
| `sqrt(x)`, `exp(x)`, `ln(x)` | the square root, exponential or natural logarithm of `x`, as `double precision` |
| `log(x)` | the base-10 logarithm of `x`, as `double precision` |
| `log(base, x)` | the logarithm of `x` to base `base`, as `double precision` |
| `power(a, b)`, `pow(a, b)` | `a` raised to the power `b`, as `double precision` |
| `a ^ b` | the same as `pow(a, b)`; `2 ^ 10` is `1024.0` |
| `mod(a, b)` | the remainder of `a / b`, with the sign of `a`: the same as `a % b`, but null when `b` is 0 |
| `div(a, b)` | `a / b` rounded towards zero, of the common type; an error when `b` is 0 |
| `fdiv(a, b)` | `a / b` rounded down, as `double precision`; `fdiv(-7, 2)` is `-4`; an error when `b` is 0 |
| `fmod(a, b)` | the remainder that goes with `fdiv`, with the sign of `b`, as `double precision`; `fmod(-7, 2)` is `1`; an error when `b` is 0 |
| `factorial(n)` | `n!` as `bigint`, for `n` from 0 to 20; outside that, an error |
| `width_bucket(v, lo, hi, count)` | the 1-based bucket `v` falls in between `lo` and `hi`; 0 outside on the low side, `count + 1` on the high side, as `integer`; with `lo > hi` the buckets run the other way; `width_bucket(4.5, 0, 10, 4)` is `2` |
| `bit_count(n)` | the number of set bits in `n`, as `bigint`; negative numbers count their two's complement bits |
| `nextafter(x, y)` | the `double precision` number right after `x` in the direction of `y`; `nextafter(1, 2)` is `1.0000000000000002` |
| `signbit(x)` | whether `x` has a minus sign, as `boolean`; also true for the `double precision` value -0 |
| `isfinite(x)`, `isinf(x)`, `isnan(x)` | whether `x` is a finite number, infinite or not a number, as `boolean` |

These functions are exact for a `decimal`, and the type of the result depends on the query. `round(x, 1)` of a `decimal(5,2)` is a
`decimal(5,1)`: the same precision, with the digits you ask for, but never more than `x` has. A negative number of
digits gives no decimal places. If `digits` is not a number but, for example, a column, the result has the decimal
places of `x`. A result that needs more than 38 digits is an error.

`round` moves a half away from zero. Only `round(x)` of a `real` or `double precision` takes the nearest even
number: `round(2.5)` is `3`, but `round(CAST(2.5 AS double precision))` is `2`.

`round_even` looks at the exact value of a `double precision`. Such a number is often a bit more or less than what
you wrote: `round_even(0.35, 1)` is `0.4`, but `round_even(CAST(0.35 AS double precision), 1)` is `0.3`.

`mod` has the type of [`a % b`](data-types.md#decimal). PostgreSQL raises an error for `mod(a, 0)`;
here it is null. `div(a, 0)` is an error, as in PostgreSQL, and `width_bucket` needs `count > 0` and
`lo` different from `hi`.

## More functions

These compute with `double precision` and return it. Angles are in radians.

| Function | Result | Example | Gives |
|---|---|---|---|
| `ceiling(x)` | the same as `ceil(x)` | `ceiling(2.1)` | `3` |
| `cbrt(x)` | the cube root | `cbrt(-27)` | `-3` |
| `log10(x)` | the logarithm to base 10 | `log10(0.01)` | `-2` |
| `log2(x)` | the logarithm to base 2 | `log2(8)` | `3` |
| `log1p(x)` | `ln(1 + x)`, also accurate for a very small `x` | `log1p(0)` | `0` |
| `even(x)` | `x` rounded away from zero to an even number | `even(2.1)` | `4` |
| `erf(x)` | the error function | `CAST(erf(1) AS decimal(9, 6))` | `0.842701` |
| `erfc(x)` | `1 - erf(x)`, also accurate for a large `x` | `CAST(erfc(1) AS decimal(9, 6))` | `0.157299` |
| `pi()` | the number π | `pi()` | `3.141592653589793` |
| `degrees(x)` | radians in degrees | `degrees(pi())` | `180` |
| `radians(x)` | degrees in radians | `radians(180)` | `3.141592653589793` |
| `sin(x)` | the sine | `CAST(sin(1) AS decimal(9, 6))` | `0.841471` |
| `cos(x)` | the cosine | `cos(0)` | `1` |
| `tan(x)` | the tangent | `tan(0)` | `0` |
| `cot(x)` | the cotangent | `CAST(cot(1) AS decimal(9, 6))` | `0.642093` |
| `asin(x)` | the angle with this sine | `asin(0)` | `0` |
| `acos(x)` | the angle with this cosine | `acos(1)` | `0` |
| `atan(x)` | the angle with this tangent | `CAST(atan(1) AS decimal(9, 6))` | `0.785398` |
| `atan2(y, x)` | the angle of the point (`x`, `y`), from -π to π | `atan2(0, -1)` | `3.141592653589793` |
| `sinh(x)` | the hyperbolic sine | `CAST(sinh(1) AS decimal(9, 6))` | `1.175201` |
| `cosh(x)` | the hyperbolic cosine | `cosh(0)` | `1` |
| `tanh(x)` | the hyperbolic tangent | `CAST(tanh(1) AS decimal(9, 6))` | `0.761594` |
| `asinh(x)` | the inverse of `sinh` | `CAST(asinh(1) AS decimal(9, 6))` | `0.881374` |
| `acosh(x)` | the inverse of `cosh` | `acosh(1)` | `0` |
| `atanh(x)` | the inverse of `tanh` | `atanh(0)` | `0` |

These are errors, as in PostgreSQL:

- `sqrt` of a negative number
- `ln`, `log`, `log10` and `log2` of zero or a negative number, `log1p` of -1 or less, and `log` to base 1
- `power` of zero to a negative power, or of a negative number to a power that is not whole
- a result of `exp` or `power` that is too large or too small for `double precision`
- `sin`, `cos`, `tan` and `cot` of infinity
- `asin`, `acos` and `atanh` of a number outside -1 to 1, and `acosh` of a number below 1

## Operators on bits

These take two integers of any size and return the larger type. Negative numbers are in two's complement. Null
gives null.

| Operator | Result | Example | Gives |
|---|---|---|---|
| `a & b` | the bits that both have | `5 & 3` | `1` |
| `a \| b` | the bits that either has | `5 \| 3` | `7` |
| `a # b`, `xor(a, b)` | the bits that only one of them has | `5 # 3` | `6` |
| `~a` | the other bits | `~5` | `-6` |
| `a << n` | `a` with its bits moved `n` places to the left, in the type of `a` | `1 << 4` | `16` |
| `a >> n` | `a` with its bits moved `n` places to the right; the sign stays | `-16 >> 2` | `-4` |

- A shift to the left drops the bits that do not fit and gives no error. `n` counts modulo 32, or modulo 64 for a
  `bigint`, so `1 << 32` is `1`.
- They bind less tightly than `+` and `*`, and tighter than `=`. All of them have the same rank and go from left to
  right: `1 | 2 & 4` is `(1 | 2) & 4`.

To keep the rows with some flag set:

```{doctest}
>>> import plasma as pm
>>> pm.sql("""
...     SELECT name
...     FROM (VALUES ('a', 1), ('b', 6), ('c', 4)) AS t(name, flags)
...     WHERE flags & 4 <> 0
...     ORDER BY name
... """).to_arrow().to_pydict()
{'name': ['b', 'c']}
```

## Examples

Every example runs against the engine:

```{doctest}
>>> import plasma as pm
>>> pm.sql("""
...     SELECT
...         abs(-3) AS a, sign(-3) AS b, ceil(2.1) AS c,
...         floor(2.9) AS d, trunc(2.9) AS e, round(2.5) AS f,
...         sqrt(9) AS g, cbrt(-27) AS h
... """).to_arrow().to_pydict()
{'a': [3],
 'b': [-1],
 'c': [Decimal('3')],
 'd': [Decimal('2')],
 'e': [Decimal('2')],
 'f': [Decimal('3')],
 'g': [3.0],
 'h': [-3.0]}
>>> pm.sql("""
...     SELECT round(12345678901234567.125, 2) AS a
... """).to_arrow().to_pydict()
{'a': [Decimal('12345678901234567.13')]}
>>> pm.sql("""
...     SELECT
...         pow(2, 10) AS a, log(100) AS b, log(2, 8) AS c,
...         log10(0.01) AS d, exp(0) AS e, ln(1) AS f,
...         mod(7, 3) AS g, mod(7, 0) AS h, div(7, 2) AS i
... """).to_arrow().to_pydict()
{'a': [1024.0], 'b': [2.0], 'c': [3.0], 'd': [-2.0], 'e': [1.0],
 'f': [0.0], 'g': [1], 'h': [None], 'i': [3]}
>>> pm.sql("""
...     SELECT
...         factorial(5) AS a, gcd(12, 18) AS b, lcm(4, 6) AS c,
...         width_bucket(4.5, 0, 10, 4) AS d, bit_count(7) AS e
... """).to_arrow().to_pydict()
{'a': [120], 'b': [6], 'c': [12], 'd': [2], 'e': [3]}
>>> pm.sql("""
...     SELECT
...         fdiv(-7, 2) AS a, fmod(-7, 2) AS b,
...         round(0.125, 2) AS c, round_even(0.125, 2) AS d,
...         nextafter(1, 2) AS e
... """).to_arrow().to_pydict()
{'a': [-4.0],
 'b': [1.0],
 'c': [Decimal('0.13')],
 'd': [Decimal('0.12')],
 'e': [1.0000000000000002]}
>>> pm.sql("""
...     SELECT
...         sin(0) AS a, cos(0) AS b, tan(0) AS c,
...         atan2(0, -1) AS d, degrees(pi()) AS e, radians(180) AS f
... """).to_arrow().to_pydict()
{'a': [0.0],
 'b': [1.0],
 'c': [0.0],
 'd': [3.141592653589793],
 'e': [180.0],
 'f': [3.141592653589793]}
>>> pm.sql("""
...     SELECT
...         asin(0) AS a, acos(1) AS b, atan(1) AS c, sinh(0) AS d,
...         cosh(0) AS e, tanh(0) AS f, asinh(0) AS g,
...         acosh(1) AS h, atanh(0) AS i, cot(1) AS j
... """).to_arrow().to_pydict()
{'a': [0.0],
 'b': [0.0],
 'c': [0.7853981633974483],
 'd': [0.0],
 'e': [1.0],
 'f': [0.0],
 'g': [0.0],
 'h': [0.0],
 'i': [0.0],
 'j': [0.6420926159343306]}
>>> pm.sql("""
...     SELECT
...         isfinite(1.0) AS a,
...         isinf('infinity'::double precision) AS b,
...         isnan('nan'::double precision) AS c
... """).to_arrow().to_pydict()
{'a': [True], 'b': [True], 'c': [True]}
>>> pm.sql("SELECT 1 / 0")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: division by zero
```

## Differences from PostgreSQL

- The last digits of a cube root, logarithm or trigonometric function can differ, as they do between C libraries.
- `log10` of a `decimal` is `double precision`. PostgreSQL returns `numeric`.
- `log2`, `log1p`, `even`, `signbit`, `fdiv`, `fmod`, `nextafter` and `round_even` are additions. DuckDB gives minus
  infinity for `log2(0)`, and infinity or NaN for `fdiv` and `fmod` by 0. Here these are errors.
- `sind`, `cosd` and the other functions with angles in degrees do not exist yet.
- `ceil`, `floor`, `trunc` and `round` return `double precision` for every input. PostgreSQL keeps
  `numeric` and `real` as they are.
- `sign` of a `decimal` is `double precision`. PostgreSQL keeps `decimal`.
