# Test data

Small fixture files used by tests. Keep files small (under 1 MiB); larger datasets are downloaded
by the benchmark harness into `bench/data/` (gitignored). Note the source and license of any
third-party file next to it.

- `csv/`: small files for CSV dialect detection tests (`semicolons.csv`, `tabs.tsv`, `quoted.csv`,
  `no_header.psv`, `crlf.csv`, `multiline.csv`, `events.csv`). Written by hand for this repo.
