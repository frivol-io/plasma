# Getting started

:::{note}
Status: not released yet. The package name is reserved for `blood-plasma` on PyPI.
:::

Once released, install Plasma with:

```sh
pip install blood-plasma
```

and import it as `plasma`:

```python
import plasma as pm
```

## Supported Pythons

CPython 3.11 or newer, including the free-threaded (no-GIL) builds `3.13t` and `3.14t`. The wheel is
`py3-none-<platform>`: it bundles `libplasma` and loads it with `ctypes`, so the same wheel works on
every supported Python, and the C API is safe to call from several Python threads at once — see the
[design notes](internals/design.md#design-python).

Run SQL over pyarrow tables, pandas DataFrames or files:

```{doctest}
>>> import pyarrow as pa
>>> import plasma as pm
>>> orders = pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
>>> pm.sql("SELECT city, sum(qty) AS total FROM orders GROUP BY city ORDER BY city").to_arrow().to_pydict()
{'city': ['Lima', 'Oslo'], 'total': [5, 5]}
```

See [SQL from Python](user-guide/sql-from-python.md) for how tables are found, and the
[quickstart](user-guide/quickstart.md) for a tour of the user guide.

To build from source, follow the commands in
[`AGENTS.md`](https://github.com/frivol-io/plasma/blob/main/AGENTS.md#commands).
