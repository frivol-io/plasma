# SQL reference

Plasma implements the SQL:2016 query language. Where the standard leaves behaviour open, Plasma
follows PostgreSQL. This reference covers statements, data types, operators, functions and the
differences from PostgreSQL.

The examples run with [`pm.sql`](../user-guide/sql-from-python.md) on small `pyarrow` tables. The docs build
tests them against the engine, so the results shown are real.

```{toctree}
:maxdepth: 1

statements
select
common-table-expressions
views
create-schema
create-table-as
alter-table
drop-table
information-schema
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
explain-json
```
