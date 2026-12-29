# String functions

Strings are UTF-8, and lengths and positions count characters (code points), not bytes: `'é'` typed as
one code point has length 1, and `'e'` with a combining accent has length 2. The functions work on `text`
in every Arrow layout. A null argument gives null, except in `concat` and `concat_ws`; `\|\|` is null when either side is null. Results follow PostgreSQL 16.

| Function | Result |
|---|---|
| `length(s)` | the number of characters |
| `lower(s)`, `upper(s)` | `s` in lowercase or uppercase, see [below](#letter-case) |
| `substring(s FROM start FOR count)` | `count` characters from `start`; without `FOR`, the rest; without `FROM`, from the first; also written `substring(s, start, count)` |
| `substring(s FROM pattern)` | the first match of the regular expression `pattern` in `s`, or null; also written `substring(s, pattern)` |
| `trim([LEADING \| TRAILING \| BOTH] chars FROM s)` | `s` without the leading or trailing characters that occur in `chars` |
| `a \|\| b` | `a` followed by `b`; null when either side is null | `'Post' \|\| 'gre' \|\| 'SQL'` | `'PostgreSQL'` |
| `concat(a, b, ...)` | all arguments joined; a null counts as an empty string, and a boolean is written as `t` or `f` |
| `strpos(s, part)` | where `part` first starts in `s`, counted from 1; 0 if it does not occur; 1 if it is empty |
| `repeat(s, n)` | `s` `n` times; a negative `n` gives an empty string |
| `reverse(s)` | `s` backwards, character by character |
| `btrim(s, chars)`, `ltrim(s, chars)`, `rtrim(s, chars)` | `s` without the characters in `chars` at both ends, the start or the end |
| `left(s, n)`, `right(s, n)` | the first or last `n` characters of `s`; a negative `n` drops that many from the other end |
| `lpad(s, n [, fill])`, `rpad(s, n [, fill])` | `s` padded on the left or right to `n` characters with `fill` (a space by default), truncated to `n` if it is longer |
| `replace(s, from, to)` | every occurrence of `from` in `s` replaced by `to`; an empty `from` changes nothing |
| `split_part(s, delim, n)` | the `n`-th part of `s` split at `delim`, counting from 1, or from the end when `n` is negative; out of range gives an empty string |
| `overlay(s placing repl from start [for count])` | `repl` in place of `count` characters of `s` at the 1-based character `start`; without `for`, the length of `repl`; also written `overlay(s, repl, start [, count])` |
| `starts_with(s, prefix)` | whether `s` starts with `prefix` |
| `ascii(s)` | the code point of the first character of `s`, as `integer`; 0 for an empty string |
| `chr(n)` | the character with code point `n`; outside 1 to 1114111, or a surrogate, is an error |
| `to_hex(n)` | `n` in lowercase hexadecimal; 8 digits, or 16 for a `bigint` |
| `md5(s)` | the MD5 digest of `s` as 32 lowercase hexadecimal characters |
| `crc32(b)` | the CRC-32 (IEEE) checksum of a `bytea`, as an unsigned `bigint` | `crc32(decode('68656c6c6f', 'hex'))` | `907060870` |
| `sha1(b)` | the SHA-1 digest of a `bytea`, as a `bytea` |
| `sha224(b)`, `sha256(b)`, `sha384(b)`, `sha512(b)` | the SHA-2 digest of a `bytea`, as a `bytea` | `encode(sha384(decode('616263', 'hex')), 'hex')` | `'cb00753f45a35e8bb5a03d699ac65007272c32ab0eded1631a8b605a43ff5bed8086072ba1e7cc2358baeca134c825a7'` |
| `get_byte(b, n)` | the byte at position `n`, from 0 | `get_byte(decode('00ff10', 'hex'), 1)` | `255` |
| `set_byte(b, n, v)` | `b` with the byte at `n` replaced by `v`, 0 to 255 | `encode(set_byte(decode('00ff10', 'hex'), 1, 7), 'hex')` | `'000710'` |
| `get_bit(b, n)` | the bit at position `n`, from the most significant bit of the first byte | `get_bit(decode('00ff10', 'hex'), 8)` | `1` |
| `set_bit(b, n, v)` | `b` with the bit at `n` set to `v`, 0 or 1 | `encode(set_bit(decode('00ff10', 'hex'), 0, 1), 'hex')` | `'80ff10'` |
| `encode(b, format)` | `b` (a `bytea`) as text in `format`, one of `'base64'` or `'hex'` |
| `decode(s, format)` | the inverse of `encode`: text in `format` as `bytea`; invalid data is an error |
| `convert_to(s, enc)` | `s` as `bytea` in encoding `enc`, only `'UTF8'` | `encode(convert_to('héllo', 'UTF8'), 'hex')` | `'68c3a96c6c6f'` |
| `convert_from(b, enc)` | `b` as text in encoding `enc`, only `'UTF8'`; invalid bytes are an error | `convert_from(convert_to('héllo', 'UTF8'), 'UTF8')` | `'héllo'` |

| Function | Result | Example | Gives |
|---|---|---|---|
| `concat_ws(separator, a, ...)` | all arguments joined with the separator between them; nulls are skipped | `concat_ws(', ', 'a', NULL, 'b')` | `'a, b'` |
| `initcap(s)` | each word with a capital first letter and the rest in lowercase; words are letters and digits | `initcap('o''neil and SONS')` | `'O'Neil And Sons'` |
| `translate(s, from, to)` | `s` with each character of `from` replaced by the one at the same place in `to`, or left out if `to` is shorter | `translate('banana', 'an', 'o')` | `'booo'` |
| `octet_length(s)` | the number of bytes | `octet_length('café')` | `5` |
| `bit_length(s)` | the number of bits, eight per byte | `bit_length('héllo')` | `48` |
| `quote_literal(s)` | `s` in single quotes, with `'` doubled | `quote_literal('O''Neil')` | `''O''Neil''` |
| `quote_nullable(v)` | like `quote_literal`, but any type is read as text and null becomes the string `NULL` | `quote_nullable(42)` | `''42''` |
| `quote_ident(s)`, `quote_identifier(s)` | `s` in double quotes if it needs them | `quote_ident('a b')` | `"a b"` |
| `format(fmt, a, ...)` | `fmt` with each `%s` replaced by the next argument and `%%` by a percent sign; other codes are an error, and a null argument is an empty string | `format('%s=%s', 'a', 1)` | `'a=1'` |
| `char_length(s)` | the same as `length(s)` | `char_length('café')` | `4` |
| `character_length(s)` | the same | `character_length('')` | `0` |
| `position(part IN s)` | the same as `strpos(s, part)` | `position('na' IN 'banana')` | `3` |

`concat_ws` is null only if the separator is.

- `substring` starts counting at `start` even if that lies before the string, so
  `substring('hello' FROM 0 FOR 3)` is `'he'`. A negative count is an error.
- `trim` treats `chars` as a set, in any order: `trim(BOTH 'xy' FROM 'xyxabyx')` is `'ab'`. Without
  `chars` it removes spaces only, not tabs or line ends. `btrim`, `ltrim` and `rtrim` are the same
  cut as a function: `btrim('xyxabyx', 'xy')` is `'ab'`.
- `left('hello', 2)` is `'he'` and `left('hello', -3)` is `'he'`; `right('hello', -3)` is `'lo'`.
- `lpad('hi', 5, 'xy')` is `'xyxhi'` and `lpad('hello', 3)` is `'hel'`. A `fill` of zero characters
  cannot pad, so `lpad('hi', 5, '')` is `'hi'`.
- `overlay('Txxxxas' placing 'hom' from 2 for 4)` is `'Thomas'`. A `start` below 1 counts into `count`, and a negative `count` is an error.
- `replace` does not overlap: `replace('aaa', 'aa', 'b')` is `'ba'`. `split_part('a,b,c', ',', -1)` is
  `'c'` and `split_part('abc', '', 1)` is `'abc'`; position 0 is an error.

The texts that `concat`, `concat_ws`, `repeat`, `lpad`, `rpad`, `replace` or `translate` returns for a batch of rows can have 256 MiB
together. More is an error, so that a call such as `repeat(s, 1000000000)` does not use up the memory.
PostgreSQL limits each value to 1 GB instead.

## LIKE and ILIKE

`s LIKE pattern` is true when the pattern matches the whole string. `%` stands for any number of
characters, `_` for exactly one, and any other character for itself. `ILIKE` compares `lower(s)` with the
pattern in lowercase.

A backslash before a character takes away its special meaning. `ESCAPE` chooses another character, and
`ESCAPE ''` turns escapes off:

| Expression | Result |
|---|---|
| `'100%' LIKE '100\%'` | true |
| `like_escape(s)` | `s` with `%`, `_` and `\` escaped for use in a `LIKE` pattern | `like_escape('100%_off')` | `'100\%\_off'` |
| `'100%' LIKE '100#%' ESCAPE '#'` | true |
| `'a\b' LIKE 'a\%' ESCAPE ''` | true |
| `'日本語' LIKE '日_語'` | true |
| `'AbC' ILIKE 'aBc'` | true |
| `'Straße' ILIKE 'STRASSE'` | false; case folding is ASCII |

## Regular expressions

`s ~ pattern` is true when the POSIX-style regular expression `pattern` matches anywhere in `s`;
`~*` ignores letter case, `!~` and `!~*` are the negations. A null operand gives null, and an invalid
pattern is an error. Patterns use the syntax of Blood's `regex` package, which follows the common
`regex` crate: `.` any character, `*` `+` `?` quantifiers, `[...]` classes with `^` and ranges,
`^` `$` anchors, `|` alternation, `(...)` groups, and `\d` `\w` `\s` and their uppercase negations.

| Function | Result |
|---|---|
| `regexp_like(s, pattern [, flags])` | the same as `s ~ pattern`; the flag `i` ignores case |
| `regexp_count(s, pattern [, start])` | how often `pattern` matches in `s`, from the 1-based character `start`, as `integer` |
| `regexp_substr(s, pattern [, start])` | the first match in `s` from `start`, or null when there is none |
| `regexp_replace(s, pattern, replacement [, flags])` | `s` with the first match of `pattern` replaced; the flag `g` replaces every match. In `replacement`, `\1` to `\9` name capture groups and `\\` is a backslash |

```sql
SELECT 'Apple' ~ '^[A-Z]', 'Apple' ~* '^apple$';
SELECT regexp_replace('2024-02-29', '(\d+)-(\d+)-(\d+)', '\3.\2.\1');
```

A pattern that ends in its escape character is an error, but only for a string that matches everything
before it and has characters left. `'abc' LIKE 'ab\'` fails and `'xyz' LIKE 'ab\'` is false, as in
PostgreSQL.

## SIMILAR TO

`s SIMILAR TO pattern` matches the whole string, like a regular expression: `%` stands for any run of
characters, `_` for exactly one, `|` alternates, `(...)` groups, and `ESCAPE` quotes the next `%`, `_`,
`|`, `(` or `)`. `NOT SIMILAR TO` is the negation. The pattern is translated to a regular expression, so
`.` and the other expression metacharacters are literal. `'100%' SIMILAR TO '100#%' ESCAPE '#'` is
true, and a pattern that ends in its escape character is an error.

| Expression | Result |
|---|---|
| `'apple pie' SIMILAR TO 'a%(p|i)e'` | true |
| `'Straße' SIMILAR TO 'Stra%'` | true |
| `'STRASSE' SIMILAR TO 'Stra%'` | false |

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
