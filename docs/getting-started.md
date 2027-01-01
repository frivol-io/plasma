# Getting started

:::{note}
Plasma is **pre-alpha** and not on PyPI yet, so `pip install` does not work today. Until then,
[build it from source](https://github.com/frivol-io/plasma/blob/main/AGENTS.md#commands).
:::

## Install

```sh
pip install blood-plasma
```

You need CPython 3.11 or newer. The free-threaded builds 3.13t and 3.14t work too.

## Platforms

Wheels are published for Linux (x86_64 and arm64, `manylinux_2_28`), macOS (arm64 and x64, macOS 15+
for x64) and Windows (x64). See [Supported platforms](internals/platforms.md) for the full tier list,
which CI jobs run on each platform and how the wheels are built.

## Run a query

Use the name of a pandas DataFrame or Arrow table as the table name:

```{doctest}
>>> import pyarrow as pa
>>> import plasma as pm
>>> orders = pa.table({
...     "city": ["Oslo", "Lima", "Oslo"],
...     "qty": [2, 5, 3],
... })
>>> result = pm.sql("""
...     SELECT city, sum(qty) AS total
...     FROM orders
...     GROUP BY city
...     ORDER BY city
... """)
>>> result.to_arrow().to_pydict()
{'city': ['Lima', 'Oslo'], 'total': [5, 5]}
```

`to_pandas()` returns the result as a pandas DataFrame instead.

## Next steps

- [Quickstart](user-guide/quickstart.md): SQL, dataframes and files in five minutes
- [SQL from Python](user-guide/sql-from-python.md): how Plasma finds your tables
- [SQL reference](sql/index.md): every statement, type and function
