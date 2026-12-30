# `plasma.formats.iceberg`

Apache Iceberg tables, read: metadata JSON, manifest lists and manifests (Avro), snapshots and time travel, partition and statistics pruning, schema evolution by field id. Catalogs: the REST catalog client in `rest.blood` (namespaces, table load/create/commit, bearer and OAuth2 auth). Deletes: position deletes, equality deletes and deletion vectors. Writes: `Table.create` and `Appender` in `write.blood` append Parquet data files plus a manifest, a manifest list and a new snapshot, committed locally (new metadata file and `version-hint.text`) or through the REST catalog; `avro_write.blood` writes the Avro files, `manifest_write.blood` the manifests, `json_write.blood` the metadata JSON, `partition.blood` the partition transforms. Row-level changes (UPDATE/DELETE/MERGE) and overwrite commits are still to come (issue #126).

- Tracking epic: Format: Apache Iceberg
- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Unit tests sit next to the code (`*_tests.blood` or `test` blocks). The REST client is tested against `http.Client.Stub`, an in-process fake, never a real socket.
- The REST client speaks HTTP(S) through the `http.Client` service. HTTPS goes over Blood's unaudited TLS: **not for production** until Blood's TLS is audited or replaced (see [`/docs/internals/design.md`](../../../docs/internals/design.md)). Keep that warning in the docs.
