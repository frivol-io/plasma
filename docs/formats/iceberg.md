# Apache Iceberg

:::{note}
Status: `pkg/formats/iceberg` reads v1, v2 and v3 tables written by other engines: the metadata JSON,
the Avro manifest lists and manifests, row-level deletes (position deletes, equality deletes and
deletion vectors), and it prunes data files with their partition values and column statistics. It
appends to v2 and v3 tables (see [Writing](#writing-append)); tables are found through a
[REST catalog](#rest-catalog), an [AWS Glue catalog](#glue-catalog), a
[Hive Metastore catalog](#hive-metastore-catalog) or a [Unity Catalog](#unity-catalog). It cannot do row-level
changes (UPDATE, DELETE, MERGE) or scan from SQL and Python yet.
:::

## REST catalog

`RestCatalog` in `pkg/formats/iceberg/rest.blood` is a client for the
[Iceberg REST catalog](https://github.com/apache/iceberg/blob/main/open-api/rest-catalog-open-api.yaml):
it lists and creates namespaces, lists tables, and loads, creates and commits tables, speaking the
catalog's JSON over an `http.Client` (any layer stack over a transport; in tests `http.Client.Stub`,
an in-process fake, stands in for the network):

```text
provide { http.Client.Stub(...) /* or a live transport */ } {
    let catalog = plasma.formats.iceberg.RestCatalog.new(.{
        endpoint: "http://localhost:8181",
        auth: .Bearer { token: "..." },
    })?
    let namespaces = catalog.list_namespaces(.None, .None, .None)?
    let ns = plasma.formats.iceberg.Namespace.single("db")
    catalog.create_namespace(ns, properties)?
    let tables = catalog.list_tables(ns, .None, .None)?
    let loaded = catalog.load_table(
        .{ r#namespace: ns, name: "events" },
    )?
    // loaded.metadata is the parsed Metadata of the table
}
```

`RestConfig` names the catalog: `endpoint` (for example `http://localhost:8181`; the API paths are
`{endpoint}/v1/...`), the optional `prefix` path segment a server advertises through
`GET /v1/config`, a `warehouse` sent as the `warehouse` query parameter of `/v1/config`, `auth`,
and extra `headers` sent with every request. `RestConfig.from_env()` reads the same from the
environment:

| Variable | Meaning |
|---|---|
| `ICEBERG_REST_URI` | catalog endpoint, required |
| `ICEBERG_REST_PREFIX` | optional `{prefix}` path segment |
| `ICEBERG_WAREHOUSE` | warehouse identifier for `/v1/config` |
| `ICEBERG_TOKEN` | static bearer token |
| `ICEBERG_CLIENT_ID`, `ICEBERG_CLIENT_SECRET` | OAuth2 client credentials (used when no `ICEBERG_TOKEN`) |
| `ICEBERG_SCOPE` | optional OAuth2 scope |
| `ICEBERG_OAUTH2_TOKEN_ENDPOINT` | token endpoint override, default `{uri}/v1/oauth/tokens` |

`auth` is one of `.None`, `.Bearer { token }` (sent as `Authorization: Bearer <token>`), or `.OAuth2 {
client_id, client_secret, token_endpoint, scope }`: the client then exchanges the credentials for an
access token at the token endpoint (`grant_type=client_credentials`, form-encoded), sends the
token as a bearer token, caches it, and fetches a new one after a `401`.

The calls and their endpoints:

| Call | Endpoint |
|---|---|
| `server_config()` | `GET /v1/config?warehouse=...` |
| `list_namespaces(parent, page_token, page_size)` | `GET /v1/{prefix}/namespaces?parent=...&pageToken=...&pageSize=...` |
| `create_namespace(ns, properties)` | `POST /v1/{prefix}/namespaces` |
| `list_tables(ns, page_token, page_size)` | `GET /v1/{prefix}/namespaces/{namespace}/tables` |
| `load_table(identifier)` | `GET /v1/{prefix}/namespaces/{namespace}/tables/{table}` |
| `create_table(ns, request)` | `POST /v1/{prefix}/namespaces/{namespace}/tables` |
| `commit_table(identifier, request)` | `POST /v1/{prefix}/namespaces/{namespace}/tables/{table}` |

In a URL path, a namespace is its levels percent-encoded and joined with `%1F` (the unit
separator), and a table name is one percent-encoded segment. `create_table` takes a
`CreateTableRequest` (`name`, `schema` and, optionally, `location`, `partition-spec`, `write-order`,
`stage-create`, `properties`); `commit_table` takes a `CommitTableRequest` (`requirements` and
`updates` as Iceberg JSON documents). Both return, like `load_table`, a `LoadTableResponse` with
the `metadata-location`, the `metadata` parsed into a `Metadata`, and the table `config`.

Every failure is an `Error` of kind `.Catalog` whose message says what happened: an invalid
endpoint, a request that failed before a response arrived, the catalog's own
`{"error": {"message", "type", "code"}}` with its HTTP status, or a response that is not the
expected JSON.

:::{warning}
`https://` endpoints go over Blood's unaudited TLS and are **not for production** until Blood's TLS
is audited or replaced ([why](../internals/design.md#remote-storage-and-tls)).
:::

## Glue catalog

`GlueCatalog` in `pkg/formats/iceberg/glue.blood` is a client for the
[AWS Glue](https://docs.aws.amazon.com/glue/latest/dg/aws-glue-api.html) API as an Iceberg catalog
(the [Glue catalog](https://iceberg.apache.org/docs/latest/aws/#glue-catalog)): a Glue database is
one namespace, a Glue table is a table. It lists namespaces (databases) and tables, and loads a
table by identifier. It speaks Glue's JSON 1.1 protocol over an `http.Client` (any layer stack over
a transport; in tests `http.Client.Stub`, an in-process fake, stands in for the network): a `POST`
to the endpoint with `Content-Type: application/x-amz-json-1.1`, `X-Amz-Target: AWSGlue.<operation>`
and a JSON body, every request signed with [Signature Version 4](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_sigv.html) (the `glue` service)
using a `std.sys.Clock` for the signing time:

```text
provide { http.Client.Stub(...) /* or a live transport */ } {
    let catalog = plasma.formats.iceberg.GlueCatalog.new(.{
        region: "us-east-1",
        credentials: .{ access_key: "...", secret_key: "...", session_token: .None },
    })?
    let namespaces = catalog.list_namespaces(.None, .None)?
    let ns = plasma.formats.iceberg.Namespace.single("db")
    let tables = catalog.list_tables(ns, .None, .None)?
    let loaded = catalog.load_table(.{ r#namespace: ns, name: "events" })?
    // loaded.table is the opened Table: current(), snapshot(id), read_file(i) work on it
}
```

`GlueConfig` names the catalog: `region` (for example `us-east-1`), `endpoint` (default
`https://glue.{region}.amazonaws.com`; override for a VPC endpoint or a fake), `catalog_id` (the
Glue catalog or account id, sent as `CatalogId` with every call when set), `credentials`, and extra
`headers` sent and signed with every request. `GlueConfig.from_env()` reads the same from the
environment:

| Variable | Meaning |
|---|---|
| `AWS_REGION` or `AWS_DEFAULT_REGION` | the region, required |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | the credentials, required |
| `AWS_SESSION_TOKEN` | session token for temporary credentials |
| `GLUE_ENDPOINT` | optional service URL override |
| `GLUE_CATALOG_ID` | optional Glue catalog (account) id |

The calls and their Glue operations:

| Call | Glue operation |
|---|---|
| `list_namespaces(page_token, max_results)` | `GetDatabases` |
| `list_tables(ns, page_token, max_results)` | `GetTables` (`DatabaseName` = the one namespace level) |
| `load_table(identifier)` | `GetTable` (`DatabaseName`, `Name`) |

`list_namespaces` and `list_tables` return the same `ListNamespacesResponse` / `ListTablesResponse`
as the REST catalog, with `next_page_token` for pagination. A Glue database is one namespace level,
so a multi-level namespace is an error before any request is sent.

`load_table` reads the Glue table's `Parameters` and takes its `metadata_location` (a Glue table
without one is not an Iceberg table and is a `.Catalog` error), fetches that `*.metadata.json`
from the object store — the store key is the location's path without its scheme and authority, so
a store rooted at the bucket reads `s3://bucket/wh/db/t/metadata/00001-....metadata.json` as
`wh/db/t/metadata/00001-....metadata.json` — parses it into a `Metadata`, and returns a `GlueTable`
with the identifier, the `metadata_location` and the opened `Table`, so the
[snapshot and read path](#snapshots-and-time-travel) works unchanged.

Every failure is an `Error` of kind `.Catalog` whose message says what happened: an invalid
config, a request that failed before a response arrived, Glue's own error (the `x-amzn-ErrorType`
header, or the `__type` and `message` of the JSON body) with its HTTP status, or a response that is
not the expected JSON. The SigV4 signer in `sigv4.blood` is verified against the
[AWS documentation example](https://docs.aws.amazon.com/general/latest/gr/sigv4-signed-request-examples.html).

:::{warning}
The default endpoint is `https://` and goes over Blood's unaudited TLS: **not for production**
until Blood's TLS is audited or replaced ([why](../internals/design.md#remote-storage-and-tls)).
:::

## Hive Metastore catalog

`HiveCatalog` in `pkg/formats/iceberg/hive.blood` is a client for a
[Hive Metastore](https://cwiki.apache.org/confluence/display/Hive/Design#Design-Metastore)
as an Iceberg catalog (the [Hive catalog](https://iceberg.apache.org/docs/latest/hive/)): a
metastore database is one namespace, a metastore table is a table. It speaks the metastore's
Thrift API (`ThriftHMSHandler` of `hive_metastore.thrift`) with the compact protocol over
TFramedTransport framing (the RPC layer of `pkg/libs/thrift`) over a `thrift.Transport` — any
layer; in tests `thrift.Transport.Stub`, an in-process fake, stands in for the network, and
`HiveHttpTransport` posts the framed messages to the metastore's HTTP endpoint (a metastore in
HTTP mode serves Thrift on its usual port) with `Content-Type: application/x-thrift`:

```text
provide {
    http.Client.Live, // or any layer stack over a transport
    plasma.formats.iceberg.HiveHttpTransport(.{
        endpoint: "http://metastore:9083", // catalog.http_config() of a thrift:// uri maps thrift://host:9083 to http://host:9083
    }),
} {
    let catalog = plasma.formats.iceberg.HiveCatalog.new(.{
        uri: "thrift://metastore:9083",
        warehouse: "s3://bucket/warehouse",
    })?
    let namespaces = catalog.list_namespaces()?
    let ns = plasma.formats.iceberg.Namespace.single("db")
    let tables = catalog.list_tables(ns)?
    let loaded = catalog.load_table(.{ r#namespace: ns, name: "events" })?
    // loaded.table is the opened Table: current(), snapshot(id), read_file(i) work on it
}
```

`HiveConfig` names the catalog from catalog properties, as a table engine passes them:
`HiveConfig.from_properties` reads `uri` (required, for example `thrift://metastore:9083` or
`http://metastore:9083`) and `warehouse` (for example `s3://bucket/warehouse` or
`/data/warehouse`; the table `db.t` lives at `{warehouse}/db.db/t`). `HiveConfig.from_env()`
reads the same from the environment:

| Variable | Meaning |
|---|---|
| `HIVE_METASTORE_URI` or `ICEBERG_HIVE_URI` | the metastore URI, required |
| `HIVE_WAREHOUSE` or `ICEBERG_WAREHOUSE` | the warehouse folder |

The calls and their metastore operations:

| Call | Metastore operation |
|---|---|
| `list_namespaces()` | `get_all_databases` |
| `list_tables(ns)` | `get_all_tables(db_name)` (the one namespace level) |
| `table_exists(identifier)` | `table_exists(db_name, table_name)` |
| `load_table(identifier)` | `get_table(db_name, table_name)` |
| `create_table(identifier, schema, spec, options)` | `create_table(table)` |
| `commit_table(identifier, new_metadata_location)` | `alter_table(db_name, table_name, new_table)` |

`list_namespaces` and `list_tables` return the same `ListNamespacesResponse` /
`ListTablesResponse` as the REST catalog; the metastore has no pagination, so `next_page_token` is
always `.None`. A metastore database is one namespace level, so a multi-level namespace is an error
before any request is sent.

`load_table` reads the metastore table's `parameters` and takes its `metadata_location` (a table
without one is not an Iceberg table and is a `.Catalog` error), fetches that `*.metadata.json`
from the object store — the store key is the location's path without its scheme and authority, so
a store rooted at the bucket reads `s3://bucket/wh/db/t/metadata/00001-....metadata.json` as
`wh/db/t/metadata/00001-....metadata.json` — parses it into a `Metadata`, and returns a `HiveTable`
with the identifier, the `metadata_location` and the opened `Table`, so the
[snapshot and read path](#snapshots-and-time-travel) works unchanged.

`create_table` writes the initial `*.metadata.json` (and `version-hint.text`) into
`{warehouse}/{db}.db/{table}/metadata/` in the object store, then registers the table in the
metastore as an external Parquet table (`EXTERNAL_TABLE`, `table_type=ICEBERG`) whose parameters
carry the `metadata_location`. `commit_table` re-points an existing table at a new metadata file
you wrote to the store: `alter_table` replaces the `metadata_location` parameter (keeping the old one
in `previous_metadata_location`, as the Iceberg Hive catalog does) and the table is reloaded from
the new location.

Every failure is an `Error` of kind `.Catalog` whose message says what happened: an invalid
config, a transport failure, a reply that is not valid Thrift, a declared metastore exception
(`MetaException`, `UnknownTableException`, `AlreadyExistsException`, ...) with its message, or
an application exception for the call.

:::{warning}
An `https://` endpoint goes over Blood's unaudited TLS: **not for production** until Blood's
TLS is audited or replaced ([why](../internals/design.md#remote-storage-and-tls)).
:::

## Unity Catalog

`UnityCatalog` in `pkg/formats/iceberg/unity.blood` is a client for the
[Unity Catalog REST API v1](https://docs.unitycatalog.io/api/1.0/overview)
(`{uri}/api/1.0/unity-catalog/...`) as an Iceberg catalog: a Unity schema is one namespace
(`<catalog>.<schema>`, two levels), a Unity table is a table. It lists, gets and creates catalogs,
schemas and tables, and loads a table by identifier. Every call is one request through an
`objstore.Transport` (any layer; in tests an in-process fake stands in for the network) with
`Authorization: Bearer <token>` — and `Content-Type: application/json` on the `POST` bodies:

```text
provide { <an objstore.Transport transport> } {
    let catalog = plasma.formats.iceberg.UnityCatalog.new(.{
        uri: "https://dbc-1234-abcd.cloud.databricks.com",
        token: "...",
        warehouse: "s3://bucket/warehouse",
    })?
    let catalogs = catalog.list_catalogs(.None, .None)?
    let schemas = catalog.list_schemas("main", .None, .None)?   // namespaces ["main", "default"], ...
    let ns = plasma.formats.iceberg.Namespace.of(["main", "db"])?
    let tables = catalog.list_tables(ns, .None, .None)?
    let loaded = catalog.load_table(.{ r#namespace: ns, name: "events" })?
    // loaded.table is the opened Table: current(), snapshot(id), read_file(i) work on it
}
```

`UnityConfig` names the catalog from catalog properties, as a table engine passes them:
`UnityConfig.from_properties` reads `uri` (required, for example
`https://dbc-1234-abcd.cloud.databricks.com` or the OSS server `http://localhost:8080`; the API
paths `{uri}/api/1.0/unity-catalog/...` are appended to it), `token` (required, the bearer token
sent with every request) and `warehouse` (for example `s3://bucket/warehouse` or
`/Volumes/main/default/warehouse`; the table `main.db.events` is created at
`{warehouse}/main/db/events`). `UnityConfig.from_env()` reads the same from the environment:

| Variable | Meaning |
|---|---|
| `UC_URI` or `UNITY_CATALOG_URI` | the server, required |
| `UC_TOKEN` or `UNITY_CATALOG_TOKEN` or `DATABRICKS_TOKEN` | the bearer token, required |
| `UC_WAREHOUSE` or `ICEBERG_WAREHOUSE` | the warehouse folder |

The calls and their endpoints:

| Call | Endpoint |
|---|---|
| `list_catalogs(page_token, max_results)` | `GET /api/1.0/unity-catalog/catalogs` |
| `get_catalog(name)` | `GET /api/1.0/unity-catalog/catalogs/{name}` |
| `create_catalog(name, storage_root, properties)` | `POST /api/1.0/unity-catalog/catalogs` |
| `list_schemas(catalog, page_token, max_results)` | `GET /api/1.0/unity-catalog/schemas?catalog_name=...` |
| `get_schema(catalog, schema)` | `GET /api/1.0/unity-catalog/schemas/{catalog}.{schema}` |
| `create_schema(catalog, name, storage_root, properties)` | `POST /api/1.0/unity-catalog/schemas` |
| `list_tables(ns, page_token, max_results)` | `GET /api/1.0/unity-catalog/tables?catalog_name=...&schema_name=...` |
| `get_table(identifier)` | `GET /api/1.0/unity-catalog/tables/{catalog}.{schema}.{table}` |
| `load_table(identifier)` | `get_table`, then the metadata file in the store |
| `create_table(identifier, schema, spec, options)` | `POST /api/1.0/unity-catalog/tables` |

In a URL path every part of a full name is percent-encoded (`main.db.my table` is
`main.db.my%20table`); the list calls paginate with `page_token`/`max_results` and answer with
`next_page_token`. `list_schemas` and `list_tables` return the same `ListNamespacesResponse` /
`ListTablesResponse` as the REST catalog; a Unity namespace is two levels, so a namespace with
another number of levels is an error before any request is sent.

`load_table` maps the Unity table to its Iceberg metadata in the volume/warehouse: the table's
`metadata_location` property when it has one, else the newest `*.metadata.json` under its
`storage_location` (or under `{warehouse}/{catalog}/{schema}/{table}` when the record carries no
location). The metadata file is read from the object store — the store key is the location's path
without its scheme and authority, so a store rooted at the bucket reads
`s3://bucket/wh/main/db/events/metadata/00001-....metadata.json` as
`wh/main/db/events/metadata/00001-....metadata.json` — parsed into a `Metadata`, and returned as a
`UnityTable` with the identifier, the `metadata_location` and the opened `Table`, so the
[snapshot and read path](#snapshots-and-time-travel) works unchanged. A table with neither a
`metadata_location` property nor a `storage_location` (and no `warehouse` configured) is not an
Iceberg table in a volume or warehouse and is a `.Catalog` error.

`create_table` writes the initial `*.metadata.json` (and `version-hint.text`) into
`{warehouse}/{catalog}/{schema}/{table}/metadata/` in the object store, then registers the table
with `POST .../tables` as an `EXTERNAL` table at that `storage_location`, its columns mapped to
Unity type names (`LONG`, `STRING`, `DECIMAL(p,s)`, `TIMESTAMP`/`TIMESTAMP_NTZ`, `ARRAY<...>`,
`MAP<...>`, `STRUCT<...>`) and its properties carrying the `metadata_location`.

Every failure is an `Error` of kind `.Catalog` whose message says what happened: an invalid
config (a non-HTTP `uri`, no host, no `token`), a request that failed before a response arrived, the
catalog's own `{"error_code": "...", "message": "..."}` with its HTTP status, or a response that is
not the expected JSON.

:::{warning}
`https://` endpoints (Databricks Cloud, for example) go over Blood's unaudited TLS: **not for
production** until Blood's TLS is audited or replaced
([why](../internals/design.md#remote-storage-and-tls)).
:::

## Open a table

```text
provide {
    objstore.Local(objstore.LocalRoot.open("/data/warehouse")?),
} {
    let table = plasma.formats.iceberg.Table.open("db/events")?
    let snapshot = table.current()? ?? table.snapshot(
        3051729675574597004,
    )?
}
```

`Table.open` takes the folder of the table in the [object store](storage.md); `""` is the root of the
store. It lists the folder's `metadata/` directory, follows `version-hint.text` when there is one, and
reads the newest `*.metadata.json` (an error if the hint names a version whose file is gone).
`Table.open_metadata(root, name)` reads one named metadata file.

The table has its `metadata`: the `format-version` (1 or 2), `table-uuid`, `location`, the schemas
with their field ids, the partition specs with their transforms, the properties, and the `snapshots`
with their ids, sequence numbers, timestamps, manifest lists and summaries.

A path that the metadata or a manifest writes is read relative to the table folder: a path under the
table's `location` is taken relative to it, a relative path as it is, and a path outside the
location is an error. A path that is already a store key is kept.

## Snapshots and time travel

```text
// by snapshot id
let s = table.snapshot(3051729675574597004)?
// newest snapshot committed at or before a time, in milliseconds
let s = table.snapshot_at(1700000200000)?
// the current snapshot, or .None if the table has none
let s = table.current()?
```

A `Snapshot` has its id, sequence number and timestamp, the schema of its `schema-id` (the current one
if it names none), the default partition spec, the summary, the `manifests` its manifest list names,
the `files` the data manifests of the list add or keep, and the `deletes` the delete manifests add.
Reading a snapshot reads its manifest list, then every manifest of the list: entries that record a
deletion (`status` 2) are left out. A manifest is read with the partition spec its list entry names, and
its statistics are keyed by field id, so a column that was renamed still matches; statistics of fields
the schema no longer has are left out.

Each `DataFile` has its `path` as the manifest writes it, its `format`, `record_count`, `size`, its
`partition` values keyed by the partition field id, the per-column counts, and the `lower_bounds`
and `upper_bounds` decoded with the type of the field they belong to. `file_key(i)` gives the store
key of `files[i]`.

## Deletes

Row-level deletes of format versions 2 and 3 come in three kinds, all listed in a snapshot's `deletes`:

- **Position deletes** (`.Position`) are Parquet files with the columns `file_path` (field id 2147483546)
  and `pos` (field id 2147483545); each row deletes one position of one data file.
- **Equality deletes** (`.Equality`) are Parquet files that hold the `equality_ids` columns of the
  manifest entry; a data row is deleted when its values in those columns equal a row of the delete file
  (a null matches only a null).
- **Deletion vectors** (`.Vector`, format version 3) are Puffin files; the manifest entry names the one
  data file it applies to (`referenced_data_file`) and where its blob starts in the file
  (`content_offset`, `content_size_in_bytes`). The blob is a big-endian length, the Roaring bitmap magic
  and the deleted positions as a Roaring bitmap, and a big-endian CRC-32 of the magic and bitmap.

A delete applies to the data files whose sequence number is not above the delete file's. `delete_key(i)`
gives the store key of `deletes[i]`; `target_path()` gives the one data file a delete applies to when
the manifest says so (a vector by its `referenced_data_file`, a position delete file by equal
`file_path` bounds).

```text
// reads every delete file of the snapshot
let deletes = snapshot.load_deletes()?
let gone = plasma.formats.iceberg.Deletes.deleted_positions(
    deletes,
    "data/events-0.parquet",
    1,
    0,
    1000,
)?
let kept = plasma.formats.iceberg.Deletes.kept_rows(
    deletes,
    "data/events-0.parquet",
    1,
    columns,
    0,
    1000,
)?
plasma.formats.iceberg.Deletes.is_fully_deleted(
    deletes,
    "data/events-0.parquet",
    1,
    1000,
)
```

`load_deletes()` reads every delete file from the store: position delete files into their `(data file,
positions)` rows, deletion vector blobs into their bitmaps (checking the Puffin magic, the length, the
vector magic and the checksum), equality delete files into their rows of values. `deleted_positions`
gives the positions of a window of rows that position deletes and vectors delete; `kept_rows` gives the
rows of a window that no delete leaves out, where `columns` pairs the field id of each equality column
with its array; `is_fully_deleted` says whether the distinct deleted positions cover a file's `record_count`.

`read_file(i)` reads the data file `i` of the snapshot and applies its deletes row by row, so the
batches it gives back hold only the live rows:

```text
// a Vec<RecordBatch> of the snapshot's schema, without the deleted rows
let batches = snapshot.read_file(0)?
```

A column the file does not have comes back as null when the schema allows it; a file whose format is not
Parquet, or whose deletion vector names a row past its end, is an error.

`prune(filter)` also skips a file that the delete manifests show to be fully covered: the deletion
vectors and position delete files that name a file delete at least its `record_count` rows. Equality
deletes never cover a file by count, because one of their rows can delete many rows of a data file.

## Skipping files

A read can skip the files that cannot have a matching row, from the partition values and the column
statistics of the manifests, like other Iceberg readers do:

```text
let filter = plasma.formats.iceberg.Filter.and([
    plasma.formats.iceberg.Filter.compare("region", .Eq, .Text("eu")),
    plasma.formats.iceberg.Filter.compare("id", .Gt, .Integer(1_000)),
])
let pruning = snapshot.prune(filter)?
for i in pruning.files {
    let key = snapshot.file_key(i)?
}
```

A `Filter` is a predicate on the rows: `Filter.compare(column, op, value)` with one of the operators
`.Eq`, `.NotEq`, `.Lt`, `.LtEq`, `.Gt`, `.GtEq`, `Filter.is_null(column, negated)` for `IS NULL` and
`IS NOT NULL`, and `Filter.and`, `Filter.or` and `Filter.not` to combine them. `Filter.all()` is true for
every row and `Filter.none()` for none. A column is named as in the table schema; a field of a struct is
`outer.inner`. Naming a column that the schema does not have is an error.

`prune(filter)` gives a `Pruning`: the indices of the files that may have a matching row, the indices of
the skipped files, and the sum of their sizes. A file is skipped only when no row of it can make the
filter true:

- A column partitioned with the `identity` transform has one value for all rows of its file, so a
  comparison with the partition value decides for the whole file. A null partition value makes every
  comparison unknown, so such a file is skipped by `=` and by `IS NOT NULL`, and kept by `IS NULL`. A
  column partitioned with another transform (`year`, `day`, `bucket[N]`, `truncate[N]`, `void`) is only
  pruned by its column statistics.
- For another column, the minimum and maximum of the file decide: `id > 100` skips a file whose maximum
  is 100 or less. The null count decides `IS NULL` and `IS NOT NULL`, and a comparison with a value that
  every row is null for. A file whose statistics are missing, or name no bound for the column, is never
  skipped because of them.
- A file whose `record_count` is zero is always skipped.

Values compare across the numeric types, so an integer column can be pruned with a double literal.
Texts compare byte by byte. A value that cannot be ordered, such as NaN, never prunes.

## Types

| Iceberg | In a `Filter` value |
|---|---|
| `boolean` | `.Boolean` |
| `int`, `long` | `.Integer` |
| `float`, `double` | `.Float`, `.Double` |
| `decimal(p, s)` | `.Decimal`, the unscaled value |
| `date` | `.Date`, days since 1970-01-01 |
| `time` | `.Time`, microseconds since midnight |
| `timestamp`, `timestamptz` | `.Timestamp`, microseconds since 1970-01-01 |
| `string` | `.Text` |
| `uuid`, `fixed[n]`, `binary` | `.Binary` |

## Writing (append)

A v2 or v3 table in an object store is created empty with `Table.create`, and rows are appended with
an `Appender` that one commit makes visible as a new snapshot:

```text
provide { objstore.Local(objstore.LocalRoot.open("/data/warehouse")?) } {
    let schema = plasma.formats.iceberg.Schema { id: 0, fields: [
        plasma.formats.iceberg.Field { id: 1, name: "id", required: true, data_type: .Long },
        plasma.formats.iceberg.Field { id: 2, name: "name", required: false, data_type: .String },
    ]}
    let spec = plasma.formats.iceberg.PartitionSpec { id: 0, fields: [
        plasma.formats.iceberg.PartitionField { name: "name", source_id: 2, field_id: 1000, transform: .Identity },
    ]}
    let table = plasma.formats.iceberg.Table.create("db/events", schema, spec, .{ format_version: 2 })?

    let a = plasma.formats.iceberg.Appender.new(table, .{})?
    a.write(batch)?                       // a RecordBatch with the columns of the current schema
    let table = a.commit_local()?         // or: a.commit_rest(catalog, identifier)?
    let snapshot = table.current()?
}
```

`Appender.write(batch)` checks the batch against the table's current schema: same columns, in the
same order and with the same types, and no null in a required column. `commit_local()` writes a new
metadata file and `version-hint.text` into the table's `metadata/` folder and returns the reopened
table; the metadata file is created, never overwritten, so a concurrent commit that won the race
makes this one fail. `commit_rest(catalog, identifier)` commits through a [REST catalog](#rest-catalog)
instead: it sends an `assert-table-uuid` and an `assert-ref-snapshot-id` requirement and an
`add-snapshot` plus a `set-snapshot-ref` update, and returns the catalog's `LoadTableResponse`.

A commit writes, in order:

- one Parquet data file per `write` batch per set of partition values, under `data/`, in a folder
  per partition field (`data/name=eu/...`, a null value as `null`, the value percent-encoded). The
  files carry the Iceberg field ids (`PARQUET:field_id`), so other engines map columns by id.
- a manifest (Avro) with one `added` entry per data file: its path, its partition values keyed by
  the partition field id, its record count and size, and per field id the value, null and NaN counts
  and the lower and upper bounds, serialized as the spec's appendix on single values writes them.
- a manifest list (Avro) naming the new manifest plus every manifest of the parent snapshot, so the
  new snapshot keeps the files and deletes of the old ones.
- the snapshot: a random id, the next sequence number, a timestamp, the manifest list, and a summary
  (`operation` `append`, `added-data-files`, `added-records`, `added-files-size`, and the totals).

Partition values come from the spec's transforms: `identity`, `void`, `year`, `month`, `day`, `hour`,
`bucket[N]` (Murmur3 x86 32-bit of the value, positive, modulo N) and `truncate[N]` on the flat types
they apply to. Only flat columns can be partition sources and can be written; a v1 table, or a batch
that does not fit the schema, is an error that says what is wrong.

What is not there yet: overwrite commits, row-level changes (UPDATE, DELETE, MERGE — tracked in
[#126](https://github.com/frivol-io/plasma/issues/126)), v1 tables, nested columns, and schema
evolution on write. A batch's rows all land in one file per partition value, so very large appends
should be split into several `write` calls.

## How the fixtures are made

The unit tests read the tables in `pkg/formats/iceberg/testdata/tables`: `events_v1` and `events_v2`
are written by pyiceberg (v1 and v2, the latter with a schema change), and `handmade_v2` is built by
hand with exactly known manifest entries. `deleted_v2` and `deleted_v3` are built by hand too, with
real Parquet data files and delete files — position deletes, an equality delete, and a Puffin file
with two deletion vectors — so the delete tests know exactly which rows live.
`pkg/formats/iceberg/testdata/generate.py` regenerates them.
