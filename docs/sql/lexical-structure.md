# Lexical structure

SQL text is UTF-8 and is read as a series of tokens: keywords, identifiers, constants, operators
and punctuation. Whitespace and comments separate tokens and otherwise have no meaning. Plasma
follows [PostgreSQL's lexical structure](https://www.postgresql.org/docs/current/sql-syntax-lexical.html);
the differences are [listed below](#differences-from-postgresql).

```{doctest}
>>> import plasma as pm
>>> pm.sql("""
...     SELECT 1 -- a comment
...         /* a block comment */ AS one
... """).to_arrow().to_pydict()
{'one': [1]}
```

## Identifiers

An unquoted identifier starts with a letter or `_` and continues with letters, digits, `_` and `$`.
Every non-ASCII character counts as a letter. `A` to `Z` fold to lower case, so `Orders`, `ORDERS`
and `orders` are the same name. Other letters keep their case: `ÉTÉ` becomes `ÉtÉ`.

```{doctest}
>>> import pyarrow as pa
>>> t = pa.table({"Order ID": [1], "ÉtÉ": [2]})
>>> pm.sql('SELECT "Order ID", "ÉtÉ" FROM t').to_arrow().to_pydict()
{'Order ID': [1], 'ÉtÉ': [2]}
>>> pm.sql("""
...     SELECT order_id
...     FROM (VALUES (1)) AS t(ORDER_ID)
... """).to_arrow().to_pydict()
{'order_id': [1]}
```

A quoted identifier keeps its case and can hold any character except the zero character. Write
`""` for a double quote inside it. It cannot be empty.

| Written | Name |
|---|---|
| `Order_ID` | `order_id` |
| `"Order ID"` | `Order ID` |
| `"5"" pipe"` | `5" pipe` |
| `U&"d\0061ta"` | `data` |

## Keywords

Keywords match in any case. The list and the categories are those of
[PostgreSQL 19](https://www.postgresql.org/docs/19/sql-keywords-appendix.html):

| Category | Can name a column or table | Can name a function or type |
|---|---|---|
| Unreserved, such as `YEAR` | yes | yes |
| Column name, such as `BETWEEN` | yes | no |
| Type or function name, such as `LEFT` | no | yes |
| Reserved, such as `SELECT` | no | no |

Some keywords, such as `YEAR` and `FROM`, can be a column label only after `AS`. A quoted
identifier is never a keyword, so `"select"` always works as a name.

## String constants

| Form | Example | Value |
|---|---|---|
| Plain; `''` is a quote, backslash is ordinary | `'it''s'` | `it's` |
| Escapes | `E'a\tb'` | `a`, tab, `b` |
| Unicode escapes | `U&'d\0061ta'` | `data` |
| Dollar-quoted; nothing is special inside | `$$it's$$`, `$q$it's$q$` | `it's` |

Strings separated only by whitespace with at least one newline are joined, so this is `'foobar'`:

```sql
'foo'
'bar'
```

`--` comments may sit between the parts, but block comments may not. Dollar-quoted strings are not
joined.

`E''` strings accept `\b`, `\f`, `\n`, `\r`, `\t`, octal bytes (`\101`), hexadecimal bytes (`\x41`)
and characters by code point (`\u0061`, `\U0001F600`). A backslash before any other character
stands for that character. The result must be valid UTF-8.

`U&''` strings and `U&""` identifiers accept `\XXXX` and `\+XXXXXX`, with `\\` for a backslash.
`UESCAPE` picks another escape character: `U&'d!0061ta' UESCAPE '!'`.

In both forms, code points above `FFFF` can also be written as a surrogate pair.

`N'abc'` is refused: Plasma does not pad or limit text, so there is no `char` type.

```{doctest}
>>> pm.sql(r"""
...     SELECT 'it''s' AS a, E'a\tb' AS b, U&'d\0061ta' AS c,
...         $$it's$$ AS d, $q$hi$q$ AS e, 'foo'
...         'bar' AS f
... """).to_arrow().to_pydict()
{'a': ["it's"], 'b': ['a\tb'], 'c': ['data'], 'd': ["it's"],
 'e': ['hi'], 'f': ['foobar']}
```

## Bit-string constants

`B'1001'` holds binary digits and `X'1FF'` holds hexadecimal digits. Both can continue on another
line like plain strings. The lexer reads them, but using one is an error: bit strings are not
supported yet; use an integer such as `0b101`, or a `bytea`.

## Numeric constants

| Form | Examples |
|---|---|
| Integer | `42`, `1_500_000` |
| Hexadecimal, octal, binary integer | `0x42F`, `0o273`, `0b1001` |
| Decimal | `3.5`, `4.`, `.001`, `5e2`, `1.925e-3` |

```{doctest}
>>> pm.sql("""
...     SELECT
...         42 AS a, 1_500_000 AS b, 0x42F AS c, 0o273 AS d,
...         0b1001 AS e, CAST(3.5 AS text) AS f,
...         CAST(5e2 AS text) AS g
... """).to_arrow().to_pydict()
{'a': [42], 'b': [1500000], 'c': [1071], 'd': [187], 'e': [9],
 'f': ['3.5'], 'g': ['500']}
```

The lexer keeps every digit, with no rounding. A single `_` may separate digits. A minus sign is an
operator, not part of the number. A letter, `_` or `$` directly after a number is an error, so
`123abc` is refused instead of being read as `123 AS abc`.

## Operators

An operator is a run of up to 63 of these characters:

```text
+ - * / < > = ~ ! @ # % ^ & | ` ?
```

- `--` and `/*` start a comment, even inside a run.
- An operator of two or more characters ends in `+` or `-` only if it also contains one of
  ``~ ! @ # % ^ & | ` ?``. So `2*-1` is `2 * -1`, but `5!=-3` contains the unknown operator
  `!=-`; write `5 != -3`.

`<>` and `!=` mean the same.

## Punctuation and parameters

`( ) [ ] , ; .` have their usual meaning. `::` is a cast, as in `'1.23'::real`. `:` , `:=`, `=>` and
`..` are tokens of their own.

`$1`, `$2` and so on are positional parameters, up to `$2147483647`. Values cannot be bound yet, so
a query that uses one is an error; see [statements](statements.md#parameters).

## Comments

`--` starts a comment that runs to the end of the line. `/* ... */` is a block comment and can
contain other block comments; each `/*` needs its own `*/`.

## Errors

A lexical error says what is wrong and carries the byte range of the text at fault, which Plasma
converts to a line and column. Both count from 1, and columns count characters.

## Differences from PostgreSQL

- Long identifiers are kept whole. PostgreSQL cuts them to 63 bytes.
- `$0`, octal escapes above `\377`, and digits that do not belong in a bit string are errors in the
  lexer. PostgreSQL refuses `$0` and bad bit-string digits later, and drops the high bits of large
  octal escapes.
- A number followed directly by `$` is an error in the lexer. PostgreSQL splits `1$1` in two, which
  is then a syntax error.
- A Unicode escape in a `U&''` string must be complete on one line of a continued string.
- The character after `UESCAPE` must be a plain string constant such as `'!'`.
