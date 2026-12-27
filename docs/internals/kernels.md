# Compute kernels

`pkg/core/kernels` holds vectorized functions over whole arrays.

## Arithmetic

`arith(op, a, b, type)` applies `+`, `-`, `*`, `/` or `%` to two arrays of the same length;
`arith_scalar` and `scalar_arith` take a constant on the right or the left. They work on every
integer and float type through the `Numeric` trait. Decimal128 is tracked in
[#180](https://github.com/frivol-io/plasma/issues/180).

They follow SQL rules:

- A null in either input gives a null. Rows that are null are never computed, so a zero divisor in
  a null row is not an error.
- Integer overflow raises `ArithmeticError` naming the type and operator, for example
  ``Int64 out of range in `+` ``. Float operations raise when a finite input gives an infinite result.
- Division or remainder by zero raises `division by zero`.
- `%` keeps the sign of the dividend (`-7 % 3` is `-1`).
