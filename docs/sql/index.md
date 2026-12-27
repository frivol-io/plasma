# SQL reference

:::{note}
Status: only the [lexer](lexical-structure.md) is implemented. See [the design notes](../internals/design.md#sql-dialect).
:::

Plasma implements the SQL:2016 query language. Where the standard leaves behaviour open, Plasma
follows PostgreSQL. This reference will cover statements, data types, operators, functions and
the differences from PostgreSQL, each with tested examples.

```{toctree}
:maxdepth: 1

cast
data-types
lexical-structure
```
