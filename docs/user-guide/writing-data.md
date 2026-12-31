# Writing data

| Format | From a `LazyFrame` | From other data |
|---|---|---|
| CSV | `frame.sink_csv(path)` | `pm.write_csv(data, path)` |
| Parquet | `frame.sink_parquet(path)` | `pm.write_parquet(data, path)` |

If the file exists, Plasma replaces it, but only after all rows are written. If the query fails, the old file
stays as it was. You can also write to a file that the same query reads.

```{testsetup}
import os, shutil, tempfile
folder, start = tempfile.mkdtemp(), os.getcwd()
os.chdir(folder)
```

## Write the result of a query

`sink_csv` and `sink_parquet` run the query and write the rows as they come, so the result can be larger
than memory:

```{doctest}
>>> import plasma as pm
>>> orders = pm.DataFrame({
...     "city": ["Oslo", "Lima", "Oslo"],
...     "qty": [2, 5, 3],
... })
>>> totals = (
...     orders.lazy()
...     .group_by(pm.col("city"))
...     .agg(pm.sum(pm.col("qty")).alias("total"))
...     .sort(pm.col("city"))
... )
>>> totals.sink_csv("totals.csv")
>>> print(open("totals.csv").read())
city,total
Lima,5
Oslo,5
<BLANKLINE>
```

```{doctest}
>>> totals.sink_parquet("totals.parquet")
>>> pm.read_parquet("totals.parquet").to_pylist()
[{'city': 'Lima', 'total': 5}, {'city': 'Oslo', 'total': 5}]
```

## Write other data

`pm.write_csv` and `pm.write_parquet` take a `DataFrame`, a `LazyFrame`, a dict of columns, a pyarrow table
or a pandas DataFrame:

```{doctest}
>>> import pyarrow as pa
>>> pm.write_csv({"city": ["Oslo", "Lima"], "qty": [2, 5]}, "a.csv")
>>> pm.write_csv(pa.table({"x": [9]}), "b.csv")
>>> pm.read_csv("b.csv").to_pylist()
[{'x': 9}]
```

A `DataFrame` also has these as methods: `df.write_csv(path)` and `df.write_parquet(path)`.

## Not possible yet

- You cannot write a Delta Lake table from Python. Only the [Blood API](../formats/delta.md) can.
- `CREATE TABLE AS`, `INSERT INTO` and `COPY` do not work in `pm.sql`. See [Statements](statements.md).

```{testcleanup}
os.chdir(start)
shutil.rmtree(folder)
```
