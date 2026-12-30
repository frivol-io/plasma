# SQL reference

Plasma implements the SQL:2016 query language. Where the standard leaves behaviour open, Plasma
follows PostgreSQL. This reference covers statements, data types, operators, functions and the
differences from PostgreSQL.

Every example on these pages runs: the docs build executes it against the real engine with
`pm.sql` (see [SQL from Python](../user-guide/sql-from-python.md)), so what you read is what
Plasma does. Tables in the examples are small `pyarrow` tables passed to `pm.sql` by name.

```{toctree}
:maxdepth: 1

statements
select
common-table-expressions
views
create-table-as
insert
copy
joins
set-operations
subqueries
window-functions
functions
math-functions
string-functions
date-functions
data-types
cast
lexical-structure
explain
```
