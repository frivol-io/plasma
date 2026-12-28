# Math functions

Numbers are `smallint`, `integer`, `bigint`, their unsigned versions, `real`, `double precision` and
`decimal`. A null argument gives null. Results follow PostgreSQL 16: `ln` and `log` of a negative number
are `NaN`, of zero `-Infinity`, and `sqrt` of a negative number is `NaN`.

| Function | Result |
|---|---|
| `abs(x)` | the absolute value, of the type of `x` |
| `sign(x)` | -1, 0 or 1, of the type of `x` |
| `ceil(x)`, `floor(x)`, `trunc(x)` | `x` rounded up, down or towards zero, as `double precision` |
| `round(x)` | `x` rounded to the nearest integer, as `double precision` |
| `round(x, digits)` | `x` rounded to `digits` decimal places, as `double precision` |
| `sqrt(x)`, `exp(x)`, `ln(x)` | the square root, exponential or natural logarithm of `x`, as `double precision` |
| `log(x)` | the base-10 logarithm of `x`, as `double precision` |
| `log(base, x)` | the logarithm of `x` to base `base`, as `double precision` |
| `power(a, b)`, `pow(a, b)` | `a` raised to the power `b`, as `double precision` |
| `mod(a, b)` | the remainder of `a / b`, with the sign of `b`; null when `b` is 0 |

`mod` has the [common type](data-types.md#common-type) of its arguments. PostgreSQL raises an error for
`mod(a, 0)` on integers; here it is null.

## Differences from PostgreSQL

- `ceil`, `floor`, `trunc` and `round` return `double precision` for every input. PostgreSQL keeps
  `numeric` and `real` as they are.
- `abs` and `sign` of a `decimal` go through `double precision`. PostgreSQL keeps `decimal`.
