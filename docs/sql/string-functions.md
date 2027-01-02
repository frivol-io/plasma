# String functions

Strings are UTF-8, and lengths and positions count characters (code points), not bytes: `'é'` typed as
one code point has length 1, and `'e'` with a combining accent has length 2. The functions work on `text`
in every Arrow layout. A null argument gives null, except in `concat` and `concat_ws`; `||` is null when either side is null. Results follow PostgreSQL 16.

```{doctest}
>>> import plasma as pm
>>> pm.sql("""
...     SELECT
...         length('café') AS len, octet_length('café') AS bytes,
...         bit_length('héllo') AS bits, lower('AbC') AS lo,
...         upper('AbC') AS up, initcap('hi THERE') AS cap,
...         char_length('café') AS chars
... """).to_arrow().to_pydict()
{'len': [4], 'bytes': [5], 'bits': [48], 'lo': ['abc'],
 'up': ['ABC'], 'cap': ['Hi There'], 'chars': [4]}
```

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
| `ends_with(s, suffix)` | whether `s` ends with `suffix` |
| `strip_prefix(s, prefix)` | `s` without `prefix` at the start, when it starts with it |
| `strip_suffix(s, suffix)` | `s` without `suffix` at the end, when it ends with it |
| `ascii(s)` | the code point of the first character of `s`, as `integer`; 0 for an empty string |
| `chr(n)` | the character with code point `n`; outside 1 to 1114111, or a surrogate, is an error |
| `to_hex(n)` | `n` in lowercase hexadecimal; a negative `n` has 8 digits, or 16 if it is a `bigint` |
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
| `to_base64(b)`, `from_base64(s)` | the same as `encode` and `decode` with `'base64'`, but `to_base64` does not break the text into lines of 76 characters, and also takes text |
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
| `instr(s, part)` | the same | `instr('banana', 'na')` | `3` |
| `levenshtein(a, b)` | the fewest characters to add, remove or replace to turn `a` into `b` | `levenshtein('kitten', 'sitting')` | `3` |
| `damerau_levenshtein(a, b)` | the same, but two neighbouring characters that change places count once | `damerau_levenshtein('form', 'from')` | `1` |
| `hamming(a, b)` | the number of places where `a` and `b` have another character; an error if they are not equally long | `hamming('karolin', 'kathrin')` | `3` |
| `jaccard(a, b)` | the characters that both have, divided by the characters that either has | `jaccard('duck', 'luck')` | `0.6` |
| `jaro_similarity(a, b)` | how alike `a` and `b` are, from 0 to 1, by the characters at about the same place | `jaro_similarity('abc', 'abd')` | `0.7777777777777777` |
| `jaro_winkler_similarity(a, b)` | the same, but higher if the first characters are equal | `jaro_winkler_similarity('abc', 'abd')` | `0.8222222222222222` |
| `url_encode(s)` | `s` for use in a URL: every byte but ASCII letters, digits and `-._~` as `%` and two hexadecimal digits | `url_encode('a b')` | `'a%20b'` |
| `url_decode(s)` | the inverse; a `+` stays a `+` | `url_decode('a%20b')` | `'a b'` |
| `hex(v)` | the bytes of a text or `bytea`, or an integer, in uppercase hexadecimal | `hex('abc')` | `'616263'` |
| `unhex(s)`, `from_hex(s)` | the same as `decode(s, 'hex')` | `hex(unhex('ff'))` | `'FF'` |
| `unicode(s)`, `ord(s)` | like `ascii(s)`, but -1 for an empty string | `unicode('é')` | `233` |
| `bin(v)` | an integer in binary, or the bytes of a text with 8 digits each; a negative integer has 64 digits | `bin(5)` | `'101'` |
| `format_bytes(n)` | a number of bytes in the largest unit that fits, from `KiB` (1,024 bytes) to `PiB`, cut off after one decimal | `format_bytes(1535)` | `'1.4 KiB'` |
| `parse_filename(path)` | what follows the last `/` or `\` | `parse_filename('in/2024/a.csv')` | `'a.csv'` |
| `parse_filename(path, true)` | the same without the extension | `parse_filename('in/2024/a.csv', true)` | `'a'` |
| `parse_dirpath(path)` | everything before the last `/` or `\` | `parse_dirpath('in/2024/a.csv')` | `'in/2024'` |
| `parse_dirname(path)` | the first folder, or the `/` or `\` that the path starts with | `parse_dirname('in/2024/a.csv')` | `'in'` |

`concat_ws` is null only if the separator is. The three similarities are 0 if one of the texts is empty.

To find names that are almost the same:

```{doctest}
>>> pm.sql("""
...     SELECT name, jaro_winkler_similarity(name, 'Jansen') AS score
...     FROM (VALUES ('Janssen'), ('Jensen'), ('Bakker')) AS p(name)
...     WHERE jaro_winkler_similarity(name, 'Jansen') > 0.8
...     ORDER BY score DESC
... """).to_arrow().to_pydict()
{'name': ['Janssen', 'Jensen'],
 'score': [0.9714285714285714, 0.9]}
```

```{doctest}
>>> pm.sql(r"""
...     SELECT
...         substring('abcdef' FROM 2 FOR 3) AS a,
...         substring('abcdef', 2, 3) AS b,
...         substring('hello' FROM 0 FOR 3) AS c,
...         substring('2024-02-29', '(\d+)-(\d+)') AS re
... """).to_arrow().to_pydict()
{'a': ['bcd'], 'b': ['bcd'], 'c': ['he'], 're': ['2024-02']}
>>> pm.sql("""
...     SELECT
...         trim('  x  ') AS a, trim(BOTH 'xy' FROM 'xyxabyx') AS b,
...         btrim('xxhixx', 'x') AS c, ltrim('xxabc', 'x') AS d,
...         rtrim('abcxx', 'x') AS e
... """).to_arrow().to_pydict()
{'a': ['x'], 'b': ['ab'], 'c': ['hi'], 'd': ['abc'], 'e': ['abc']}
>>> pm.sql("""
...     SELECT
...         concat('a', 1, true, NULL) AS a,
...         concat_ws('-', 'a', NULL, 'b') AS b,
...         'Post' || 'gre' || 'SQL' AS c, 'a' || NULL AS n
... """).to_arrow().to_pydict()
{'a': ['a1t'], 'b': ['a-b'], 'c': ['PostgreSQL'], 'n': [None]}
>>> pm.sql("""
...     SELECT
...         left('abcdef', 2) AS a, right('abcdef', 2) AS b,
...         left('abcdef', -2) AS c, lpad('hi', 5, 'xy') AS d,
...         rpad('hi', 5) AS e, lpad('hello', 3) AS f
... """).to_arrow().to_pydict()
{'a': ['ab'], 'b': ['ef'], 'c': ['abcd'], 'd': ['xyxhi'],
 'e': ['hi   '], 'f': ['hel']}
>>> pm.sql("""
...     SELECT
...         repeat('ab', 3) AS a, repeat('ab', -1) AS b,
...         reverse('abc') AS c, replace('aaa', 'aa', 'b') AS d
... """).to_arrow().to_pydict()
{'a': ['ababab'], 'b': [''], 'c': ['cba'], 'd': ['ba']}
>>> pm.sql("""
...     SELECT
...         split_part('a,b,c', ',', 2) AS a,
...         split_part('a,b,c', ',', -1) AS b,
...         translate('banana', 'an', 'o') AS c
... """).to_arrow().to_pydict()
{'a': ['b'], 'b': ['c'], 'c': ['booo']}
>>> pm.sql("""
...     SELECT
...         overlay('abcdef', 'XX', 3, 2) AS a,
...         overlay('Txxxxas' placing 'hom' from 2 for 4) AS b
... """).to_arrow().to_pydict()
{'a': ['abXXef'], 'b': ['Thomas']}
>>> pm.sql("""
...     SELECT
...         position('b' IN 'abc') AS a, strpos('abc', 'b') AS b,
...         starts_with('abc', 'ab') AS c, ends_with('abc', 'bc') AS d,
...         ascii('A') AS e, chr(65) AS f
... """).to_arrow().to_pydict()
{'a': [2], 'b': [2], 'c': [True], 'd': [True], 'e': [65], 'f': ['A']}
>>> pm.sql("""
...     SELECT
...         strip_prefix('apple', 'app') AS a,
...         strip_suffix('apple', 'ple') AS b,
...         strip_prefix('xple', 'app') AS c
... """).to_arrow().to_pydict()
{'a': ['le'], 'b': ['ap'], 'c': ['xple']}
>>> pm.sql("""
...     SELECT
...         quote_ident('Foo Bar') AS a,
...         quote_literal('O''Neil') AS b,
...         quote_nullable(NULL) AS c, quote_nullable(42) AS d,
...         format('%s=%s (%%)', 'a', 1) AS e
... """).to_arrow().to_pydict()
{'a': ['"Foo Bar"'], 'b': ["'O''Neil'"], 'c': ['NULL'],
 'd': ["'42'"], 'e': ['a=1 (%)']}
>>> pm.sql("""
...     SELECT
...         to_hex(255) AS a, md5('abc') AS b,
...         like_escape('100%_off') AS c
... """).to_arrow().to_pydict()
{'a': ['ff'],
 'b': ['900150983cd24fb0d6963f7d28e17f72'],
 'c': ['100\\%\\_off']}
```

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

`bytea` values come from `decode`, `convert_to`, the SHA functions or table columns; a string cast
to `bytea` directly, as in `'\x61'::bytea`, is not supported yet.

```{doctest}
>>> pm.sql("""
...     SELECT
...         encode(decode('616263', 'hex'), 'hex') AS a,
...         encode(decode('616263', 'hex'), 'base64') AS b,
...         crc32(decode('68656c6c6f', 'hex')) AS c,
...         get_byte(decode('00ff10', 'hex'), 1) AS d,
...         get_bit(decode('00ff10', 'hex'), 8) AS e
... """).to_arrow().to_pydict()
{'a': ['616263'], 'b': ['YWJj'], 'c': [907060870], 'd': [255],
 'e': [1]}
>>> pm.sql("""
...     SELECT
...         encode(set_byte(decode('00ff10', 'hex'), 1, 7), 'hex')
...             AS a,
...         encode(set_bit(decode('00ff10', 'hex'), 0, 1), 'hex')
...             AS b,
...         encode(sha256(decode('61', 'hex')), 'hex') AS c
... """).to_arrow().to_pydict()
{'a': ['000710'],
 'b': ['80ff10'],
 'c': ['ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb']}
>>> pm.sql("""
...     SELECT
...         convert_from(convert_to('héllo', 'UTF8'), 'UTF8') AS v,
...         encode(convert_to('héllo', 'UTF8'), 'hex') AS w
... """).to_arrow().to_pydict()
{'v': ['héllo'], 'w': ['68c3a96c6c6f']}
```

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

```{doctest}
>>> pm.sql(r"""
...     SELECT
...         '100%' LIKE '100\%' AS a, 'abc' ILIKE 'A_C' AS b,
...         'abc' NOT LIKE 'x%' AS c,
...         '100%' LIKE '100#%' ESCAPE '#' AS d,
...         '日本語' LIKE '日_語' AS e
... """).to_arrow().to_pydict()
{'a': [True], 'b': [True], 'c': [True], 'd': [True], 'e': [True]}
```

## Regular expressions

`s ~ pattern` is true when the POSIX-style regular expression `pattern` matches anywhere in `s`;
`~*` ignores letter case, `!~` and `!~*` are the negations. Null gives null, and an invalid pattern is an error.

A pattern can use:

- `.` for any character, and `[...]` for a set of characters, with `^` and ranges
- `*`, `+` and `?` to repeat
- `^` and `$` for the start and the end
- `|` for a choice, and `(...)` for a group
- `\d`, `\w` and `\s` for digits, word characters and whitespace, and `\D`, `\W` and `\S` for the opposite

This is the syntax of Blood's `regex` package, which follows Rust's `regex` crate.

| Function | Result |
|---|---|
| `regexp_like(s, pattern [, flags])` | the same as `s ~ pattern`; the flag `i` ignores case, and any other flag is an error |
| `contains(s, pattern)` | the same as `s ~ pattern`, under another name |
| `regexp_full_match(s, pattern)` | whether `pattern` matches all of `s` |
| `regexp_extract(s, pattern [, group])` | the part of the first match that is in capture group `group`, counted from 1, or the whole match without `group`. An empty string when there is no match or the group is not part of it; an error when `pattern` has no such group |
| `regexp_escape(s)` | `s` with a backslash before each character that has a meaning in a pattern, to find `s` itself |
| `regexp_count(s, pattern [, start])` | how often `pattern` matches in `s`, from the character `start` (1 is the first, and a lower number is an error), as `integer` |
| `regexp_substr(s, pattern [, start])` | the first match in `s` from `start`, or null when there is none |
| `regexp_replace(s, pattern, replacement [, flags])` | `s` with the first match of `pattern` replaced; the flag `g` replaces every match. In `replacement`, `\1` to `\9` name capture groups, `\&` is the whole match and `\\` is a backslash |

```sql
SELECT 'Apple' ~ '^[A-Z]', 'Apple' ~* '^apple$';
SELECT regexp_replace('2024-02-29', '(\d+)-(\d+)-(\d+)',
    '\3.\2.\1');
```

```{doctest}
>>> pm.sql("""
...     SELECT
...         'Apple' ~ '^[A-Z]' AS a, 'Apple' ~* '^apple$' AS b,
...         'Apple' !~ '^b' AS c
... """).to_arrow().to_pydict()
{'a': [True], 'b': [True], 'c': [True]}
>>> pm.sql(r"""
...     SELECT
...         regexp_like('AbC', '^abc$', 'i') AS a,
...         regexp_count('aaa', 'a') AS b,
...         regexp_substr('abc', 'b') AS c,
...         regexp_replace('2024-02-29', '(\d+)-(\d+)-(\d+)',
...             '\3.\2.\1') AS d,
...         regexp_replace('aaa', 'a', 'b', 'g') AS e
... """).to_arrow().to_pydict()
{'a': [True], 'b': [3], 'c': ['b'], 'd': ['29.02.2024'],
 'e': ['bbb']}
>>> pm.sql(r"""
...     SELECT
...         regexp_extract('2024-02-29', '(\d+)-(\d+)', 2) AS a,
...         regexp_full_match('2024-02-29', '\d+') AS b,
...         regexp_escape('1+1') AS c
... """).to_arrow().to_pydict()
{'a': ['02'], 'b': [False], 'c': ['1\\+1']}
```

A pattern that ends in its escape character is an error, but only for a string that matches everything
before it and has characters left. `'abc' LIKE 'ab\'` fails and `'xyz' LIKE 'ab\'` is false, as in
PostgreSQL.

## SIMILAR TO

`s SIMILAR TO pattern` is true when the pattern matches the whole string. `NOT SIMILAR TO` is the negation.

- `%` stands for any number of characters, `_` for exactly one
- `|` is a choice, and `(...)` a group
- `ESCAPE` sets the character that makes the next `%`, `_`, `|`, `(` or `)` an ordinary one:
  `'100%' SIMILAR TO '100#%' ESCAPE '#'` is true. A pattern cannot end with it
- `.` and other characters that are special in regular expressions are ordinary here

| Expression | Result |
|---|---|
| `'apple pie' SIMILAR TO 'a%(p|i)e'` | true |
| `'Straße' SIMILAR TO 'Stra%'` | true |
| `'STRASSE' SIMILAR TO 'Stra%'` | false |

```{doctest}
>>> pm.sql("""
...     SELECT
...         'apple pie' SIMILAR TO 'a%(p|i)e' AS a,
...         'Straße' SIMILAR TO 'Stra%' AS b,
...         'STRASSE' SIMILAR TO 'Stra%' AS c,
...         '100%' SIMILAR TO '100#%' ESCAPE '#' AS d
... """).to_arrow().to_pydict()
{'a': [True], 'b': [True], 'c': [False], 'd': [True]}
```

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

```{doctest}
>>> pm.sql("""
...     SELECT
...         upper('ß') AS a, upper('ﬁ') AS b, lower('ΑΣ') AS c,
...         lower('İ') AS d
... """).to_arrow().to_pydict()
{'a': ['ß'], 'b': ['ﬁ'], 'c': ['ασ'], 'd': ['i']}
```

The mapping is from Unicode 18. An older PostgreSQL or C library leaves letters alone that were added or
given a counterpart later.

## Differences from PostgreSQL

- `btrim`, `ltrim` and `rtrim` need the characters to remove as a second argument; the one-argument
  forms are errors. PostgreSQL also allows them to be left out. `trim(s)` removes spaces only.
- `char`/`varchar` with a length do not exist; there is no `N'abc'` string constant.
- Case mapping is Unicode's simple mapping, as with PostgreSQL's C locale; see
  [letter case](#letter-case) for the differences from ICU locales.
- A string cast to `bytea` (`'\x61'::bytea`) is not supported yet; use `decode('61', 'hex')`.
