# Math functions

Numbers are `smallint`, `integer`, `bigint`, their unsigned versions, `real`, `double precision` and
`decimal`. A null argument gives null. Results follow PostgreSQL 16.

| Function | Result |
|---|---|
| `abs(x)` | the absolute value, of the type of `x` |
| `sign(x)` | -1, 0 or 1, of the type of `x`, or `double precision` for a `decimal` |
| `ceil(x)`, `floor(x)`, `trunc(x)` | `x` rounded up, down or towards zero, as `double precision` |
| `trunc(x, digits)` | `x` cut off at `digits` decimal places, towards zero, as `double precision` |
| `gcd(a, b)`, `lcm(a, b)` | the greatest common divisor, or the least common multiple, of two integers, as `bigint` |
| `round(x)` | `x` rounded to the nearest integer, as `double precision` |
| `round(x, digits)` | `x` rounded to `digits` decimal places, as `double precision` |
| `sqrt(x)`, `exp(x)`, `ln(x)` | the square root, exponential or natural logarithm of `x`, as `double precision` |
| `log(x)` | the base-10 logarithm of `x`, as `double precision` |
| `log(base, x)` | the logarithm of `x` to base `base`, as `double precision` |
| `power(a, b)`, `pow(a, b)` | `a` raised to the power `b`, as `double precision` |
| `a ^ b` | the same as `pow(a, b)` | `2 ^ 10` | `1024.0` |
| `mod(a, b)` | the remainder of `a / b`, with the sign of `a`: the same as `a % b`, but null when `b` is 0 |
| `div(a, b)` | `a / b` rounded towards zero, of the common type; an error when `b` is 0 |
| `factorial(n)` | `n!` as `bigint`, for `n` from 0 to 20; outside that, an error |
| `width_bucket(v, lo, hi, count)` | the 1-based bucket `v` falls in between `lo` and `hi`; 0 outside on the low side, `count + 1` on the high side, as `integer`; with `lo > hi` the buckets run the other way | `width_bucket(4.5, 0, 10, 4)` | `2` |
| `bit_count(n)` | the number of set bits in `n`, as `bigint`; negative numbers count their two's complement bits |
| `isfinite(x)`, `isinf(x)`, `isnan(x)` | whether `x` is a finite number, infinite or not a number, as `boolean` |

`round` moves a half away from zero. Only `round(x)` of a `real` or `double precision` takes the nearest even
number: `round(2.5)` is `3`, but `round(CAST(2.5 AS double precision))` is `2`.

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

These are errors, as in PostgreSQL: `sqrt` of a negative number, `ln`, `log` and `log10` of zero or a negative
number, `log` to base 1, `power` of zero to a negative power or of a negative number to a power that is not whole,
and a result of `exp` or `power` that is too large or too small for `double precision`. So are `sin`, `cos`,
`tan` and `cot` of infinity, `asin`, `acos` and `atanh` of a number outside -1 to 1, and `acosh` of a number below 1.

## Differences from PostgreSQL

- The last digits of a cube root, logarithm or trigonometric function can differ, as they do between C libraries.
- `log10` of a `decimal` is `double precision`. PostgreSQL returns `numeric`.
- `sind`, `cosd` and the other functions with angles in degrees do not exist yet.
- `ceil`, `floor`, `trunc` and `round` return `double precision` for every input. PostgreSQL keeps
  `numeric` and `real` as they are.
- `sign` of a `decimal` is `double precision`. PostgreSQL keeps `decimal`.
