# String functions

:::{note}
Status: the kernels for these functions exist; calling them from SQL comes with the planner.
:::

Strings are UTF-8, and lengths and positions count characters (code points), not bytes: `'é'` typed as
one code point has length 1, and `'e'` with a combining accent has length 2. The functions work on `text`
in every Arrow layout. A null argument gives null, except in `concat`. Results follow PostgreSQL 16.

| Function | Result |
|---|---|
| `length(s)` | the number of characters |
| `lower(s)`, `upper(s)` | `s` in lowercase or uppercase, see [below](#letter-case) |
| `position(part IN s)` | where `part` first starts, counted from 1; 0 if it does not occur; 1 if it is empty |
| `substring(s FROM start FOR count)` | `count` characters from `start`; without `FOR`, the rest; without `FROM`, from the first; also written `substring(s, start, count)` |
| `trim([LEADING \| TRAILING \| BOTH] chars FROM s)` | `s` without the leading or trailing characters that occur in `chars` |
| `a \|\| b` | `a` followed by `b` |
| `concat(a, b, ...)` | all arguments joined; a null counts as an empty string |
| `strpos(s, part)` | where `part` first starts in `s`, counted from 1; 0 if it does not occur |
| `repeat(s, n)` | `s` `n` times; a negative `n` gives an empty string |
| `reverse(s)` | `s` backwards, character by character |
| `btrim(s, chars)`, `ltrim(s, chars)`, `rtrim(s, chars)` | `s` without the characters in `chars` at both ends, the start or the end |
| `left(s, n)`, `right(s, n)` | the first or last `n` characters of `s`; a negative `n` drops that many from the other end |
| `lpad(s, n [, fill])`, `rpad(s, n [, fill])` | `s` padded on the left or right to `n` characters with `fill` (a space by default), truncated to `n` if it is longer |

- `substring` starts counting at `start` even if that lies before the string, so
  `substring('hello' FROM 0 FOR 3)` is `'he'`. A negative count is an error.
- `trim` treats `chars` as a set, in any order: `trim(BOTH 'xy' FROM 'xyxabyx')` is `'ab'`. Without
  `chars` it removes spaces only, not tabs or line ends. `btrim`, `ltrim` and `rtrim` are the same
  cut as a function: `btrim('xyxabyx', 'xy')` is `'ab'`.
- `left('hello', 2)` is `'he'` and `left('hello', -3)` is `'he'`; `right('hello', -3)` is `'lo'`.
- `lpad('hi', 5, 'xy')` is `'xyxhi'` and `lpad('hello', 3)` is `'hel'`. A `fill` of zero characters
  cannot pad, so `lpad('hi', 5, '')` is `'hi'`; PostgreSQL pads with spaces there.

## LIKE and ILIKE

`s LIKE pattern` is true when the pattern matches the whole string. `%` stands for any number of
characters, `_` for exactly one, and any other character for itself. `ILIKE` compares `lower(s)` with the
pattern in lowercase.

A backslash before a character takes away its special meaning. `ESCAPE` chooses another character, and
`ESCAPE ''` turns escapes off:

| Expression | Result |
|---|---|
| `'100%' LIKE '100\%'` | true |
| `'100%' LIKE '100#%' ESCAPE '#'` | true |
| `'a\b' LIKE 'a\%' ESCAPE ''` | true |
| `'日本語' LIKE '日_語'` | true |

A pattern that ends in its escape character is an error, but only for a string that matches everything
before it and has characters left. `'abc' LIKE 'ab\'` fails and `'xyz' LIKE 'ab\'` is false, as in
PostgreSQL.

## Letter case

`lower`, `upper` and `ILIKE` use Unicode's simple mapping, which replaces one character by one character
and does not depend on the language or the neighbouring letters. PostgreSQL does the same with a locale of
the C library. Its ICU locales use the full mapping, so these results differ:

| Expression | Plasma | PostgreSQL with ICU |
|---|---|---|
| `upper('ß')` | `ß` | `SS` |
| `upper('ﬁ')` (one ligature) | `ﬁ` | `FI` |
| `lower('ΑΣ')` | `ασ` | `ας` |
| `lower('İ')` | `i` | `i` and a combining dot |

The mapping is from Unicode 18. An older PostgreSQL or C library leaves letters alone that were added or
given a counterpart later.
