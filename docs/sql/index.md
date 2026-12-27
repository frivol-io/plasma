# SQL reference

:::{note}
Status: Plasma parses the [SELECT statements](select.md) and [joins](joins.md) described here, but cannot run
SQL yet. See [the design notes](../internals/design.md#sql-dialect).
:::

Plasma implements the SQL:2016 query language. Where the standard leaves behaviour open, Plasma
follows PostgreSQL. This reference will cover statements, data types, operators, functions and
the differences from PostgreSQL, each with tested examples.

```{toctree}
:maxdepth: 1

cast
data-types
functions
joins
lexical-structure
select
string-functions
```
