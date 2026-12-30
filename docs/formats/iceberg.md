# Apache Iceberg

:::{note}
Status: `pkg/formats/iceberg` reads v1 and v2 tables written by other engines: the metadata JSON, the
Avro manifest lists and manifests, and it prunes data files with their partition values and column
statistics. Tables are found through a [REST catalog](#rest-catalog). It cannot write tables, read
delete files, or scan from SQL and Python yet.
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
    let loaded = catalog.load_table(.{ r#namespace: ns, name: "events" })?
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

## Open a table

```text
provide { objstore.Local(objstore.LocalRoot.open("/data/warehouse")?) } {
    let table = plasma.formats.iceberg.Table.open("db/events")?
    let snapshot = table.current()? ?? table.snapshot(3051729675574597004)?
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
let s = table.snapshot(3051729675574597004)?              // by snapshot id
let s = table.snapshot_at(1700000200000)?              // newest snapshot committed at or before a time, in milliseconds
let s = table.current()?                                 // the current snapshot, or .None if the table has none
```

A `Snapshot` has its id, sequence number and timestamp, the schema of its `schema-id` (the current one
if it names none), the default partition spec, the summary, the `manifests` its manifest list names,
and the `files` those manifests add or keep. Reading a snapshot reads its manifest list, then every
data manifest of the list: entries that record a deletion (`status` 2) and delete-file entries are left
out, and so are delete manifests. A manifest is read with the partition spec its list entry names, and
its statistics are keyed by field id, so a column that was renamed still matches; statistics of fields
the schema no longer has are left out.

Each `DataFile` has its `path` as the manifest writes it, its `format`, `record_count`, `size`, its
`partition` values keyed by the partition field id, the per-column counts, and the `lower_bounds`
and `upper_bounds` decoded with the type of the field they belong to. `file_key(i)` gives the store
key of `files[i]`.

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

## How the fixtures are made

The unit tests read the tables in `pkg/formats/iceberg/testdata/tables`: `events_v1` and `events_v2`
are written by pyiceberg (v1 and v2, the latter with a schema change), and `handmade_v2` is built by
hand with exactly known manifest entries. `pkg/formats/iceberg/testdata/generate.py` regenerates
them.
