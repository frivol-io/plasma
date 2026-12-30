# Formats and storage

:::{note}
Status: design only, except for the formats with a page of their own below.
:::

| Format | Read | Write |
|---|---|---|
| CSV | [Blood API only](csv.md) | [Blood API only](csv.md#writing) |
| Parquet | [Blood API only](parquet.md) | [Blood API only](parquet.md#writing-a-file) |
| JSON / NDJSON | [NDJSON read, Blood API only](json.md) | [NDJSON and array write, Blood API only](json.md#writing) |
| Delta Lake | [SQL, Python and Blood API](delta.md#query-a-table-from-sql-and-python) | [append and overwrite, Blood API only](delta.md#write-to-a-table) |
| Apache Iceberg | [REST catalog client, table reads](iceberg.md) | planned (M8) |

| Storage | Status |
|---|---|
| Local files | planned (M1) |
| S3, GCS, Azure Blob/ADLS, HTTP(S) | planned (M5), **not for production** until Blood's TLS is audited or replaced ([why](../internals/design.md#remote-storage-and-tls)) |

```{toctree}
:maxdepth: 1

parquet
delta
iceberg
storage
csv
json
```
