# SQL reference

:::{note}
Status: Plasma parses the [SELECT statements](select.md), [joins](joins.md),
[set operations](set-operations.md), [window functions](window-functions.md) and [EXPLAIN](explain.md) described here, but cannot run SQL yet. See [the design notes](../internals/design.md#sql-dialect).
:::

Plasma implements the SQL:2016 query language. Where the standard leaves behaviour open, Plasma
follows PostgreSQL. This reference will cover statements, data types, operators, functions and
the differences from PostgreSQL, each with tested examples.

```{toctree}
:maxdepth: 1

cast
data-types
date-functions
explain
functions
joins
lexical-structure
math-functions
select
set-operations
string-functions
subqueries
window-functions
```
