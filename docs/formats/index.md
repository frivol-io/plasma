# Formats and storage

| Format | From SQL and Python | From Blood |
|---|---|---|
| [CSV](csv.md) | read and write | read and write |
| [Parquet](parquet.md) | read and write | read and write |
| [Delta Lake](delta.md) | read | read and write |
| [Apache Iceberg](iceberg.md) | not yet | read and append |
| [JSON and NDJSON](json.md) | not yet | read and write |

From Python, start with [Reading data](../user-guide/reading-data.md) and
[Writing data](../user-guide/writing-data.md). Files must be on the local disk. The pages below describe
each format in detail, with the Blood API.

```{toctree}
:maxdepth: 1

parquet
delta
iceberg
storage
csv
json
```
