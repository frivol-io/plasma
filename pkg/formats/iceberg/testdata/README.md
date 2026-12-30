# Iceberg test fixtures

`tables/` holds the tables the unit tests read:

- `events_v1`, a format-version 1 table written by pyiceberg, with an identity partition on `name`
  and two snapshots.
- `events_v2`, a format-version 2 table written by pyiceberg, partitioned by `region` (identity) and
  `at_day` (`day`), with three snapshots and a schema change (the `note` column) in the last one.
- `handmade_v2`, a format-version 2 table built by hand: JSON metadata and fastavro manifests with
  exactly known entries, including a deleted-entry tombstone and a file with no rows, for the pruning
  tests.

All paths inside the fixtures are relative to the table folder, so the tables read the same from any
checkout. Regenerate them from the repo root with:

```sh
uv run --no-project --python 3.12 pkg/formats/iceberg/testdata/generate.py
```

The generator patches `uuid.uuid4` so the generated file names are stable across runs. Snapshot ids
and timestamps are not stable; the tests read them from the metadata.
