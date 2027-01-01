# Reading data

| Format | Start a query | Read all rows now |
|---|---|---|
| CSV | `pm.scan_csv(path)` | `pm.read_csv(path)` |
| Parquet | `pm.scan_parquet(path)` | `pm.read_parquet(path)` |
| Delta Lake | `pm.scan_delta(path)` | `pm.read_delta(path)` |

The `scan_` functions return a `LazyFrame`. Plasma reads the file when you call `collect()`, and only the
parts the query needs. The `read_` functions return a `DataFrame` with all rows.

```{testsetup}
import os, shutil, tempfile
folder, start = tempfile.mkdtemp(), os.getcwd()
os.chdir(folder)
with open("orders.csv", "w") as f:
    _ = f.write("city,qty\nOslo,2\nLima,5\nOslo,3\n")
import json
import pyarrow as pa
import pyarrow.parquet as pq
pq.write_table(pa.table({"city": ["Oslo", "Lima"], "qty": [2, 5]}), "orders.parquet")
os.makedirs("events/_delta_log")
pq.write_table(pa.table({"id": [1, 2], "city": ["Oslo", "Lima"]}), "events/part-0.parquet")
pq.write_table(pa.table({"id": [3], "city": ["Rome"]}), "events/part-1.parquet")
schema = {"type": "struct", "fields": [
    {"name": "id", "type": "long", "nullable": False},
    {"name": "city", "type": "string", "nullable": True},
]}
def add(path):
    return {"add": {"path": path, "partitionValues": {}, "size": os.path.getsize("events/" + path),
                    "modificationTime": 0, "dataChange": True}}
def commit(version, seconds, *actions):
    log = f"events/_delta_log/{version:020}.json"
    with open(log, "w") as f:
        f.write("".join(json.dumps(action) + "\n" for action in actions))
    os.utime(log, (seconds, seconds))
commit(
    0,
    1767225600,
    {"protocol": {"minReaderVersion": 1, "minWriterVersion": 2}},
    {"metaData": {"id": "t", "format": {"provider": "parquet", "options": {}},
                  "schemaString": json.dumps(schema), "partitionColumns": [],
                  "configuration": {}, "createdTime": 0}},
    add("part-0.parquet"),
)
commit(1, 1769904000, add("part-1.parquet"))
```

## CSV

The first line must hold the column names. Plasma works out the types from the first rows.

```{doctest}
>>> import plasma as pm
>>> orders = pm.scan_csv("orders.csv")
>>> orders.filter(pm.col("qty") > 2).collect().to_pylist()
[{'city': 'Lima', 'qty': 5}, {'city': 'Oslo', 'qty': 3}]
```

The file can be larger than memory: Plasma reads it in pieces of about 1 MiB. A line that breaks the
CSV rules stops the query with an error. See [CSV](../formats/csv.md) for these rules.

## Parquet

```{doctest}
>>> orders = pm.scan_parquet("orders.parquet")
>>> large = orders.filter(pm.col("qty") > 2)
>>> large.collect().to_pylist()
[{'city': 'Lima', 'qty': 5}]
```

Plasma reads only the columns you use, and skips parts of the file that cannot match your filter. To see
how much it read and skipped, use `explain(analyze=True)`:

```{doctest}
>>> text = large.explain(analyze=True).split("Execution")[1]
>>> print(text.split("Operators")[0])
<BLANKLINE>
  Result rows: 1
  Spilled bytes: 0
  Scan pipeline 1: values read 3, pages read 2,
    pages skipped 0, row groups read 1,
    skipped by statistics 0, by bloom filter 0,
    by page index 0
<BLANKLINE>
<BLANKLINE>
```

[How Plasma optimizes queries](optimizing.md#data-in-parquet-files-is-skipped) explains how to skip more.

## Delta Lake

Pass the folder of the table, the one that contains `_delta_log`:

```{doctest}
>>> events = pm.scan_delta("events")
>>> events.filter(pm.col("id") > 1).collect().to_pylist()
[{'id': 2, 'city': 'Lima'}, {'id': 3, 'city': 'Rome'}]
```

To read an older version, pass its number or a time:

```{doctest}
>>> pm.read_delta("events", version=0).to_pylist()
[{'id': 1, 'city': 'Oslo'}, {'id': 2, 'city': 'Lima'}]
>>> pm.read_delta("events", at="2026-01-15T12:00:00Z").to_pylist()
[{'id': 1, 'city': 'Oslo'}, {'id': 2, 'city': 'Lima'}]
```

See [Delta Lake](../formats/delta.md) for the features it supports.

## Files in SQL

Pass the path as a keyword argument, and use its name in the query:

```{doctest}
>>> pm.sql("""
...     SELECT city, sum(qty) AS total
...     FROM sales
...     GROUP BY city
...     ORDER BY city
... """, sales="orders.csv").to_arrow().to_pydict()
{'city': ['Lima', 'Oslo'], 'total': [5, 5]}
```

This works for Parquet files and Delta tables too. For an older version of a Delta table, pass
`pm.DeltaTable`:

```{doctest}
>>> old = pm.DeltaTable("events", version=0)
>>> pm.sql(
...     "SELECT count(*) AS n FROM events", events=old
... ).to_arrow().to_pydict()
{'n': [2]}
```

```{testcleanup}
os.chdir(start)
shutil.rmtree(folder)
```
