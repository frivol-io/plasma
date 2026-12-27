# Test files

`encodings_v1.parquet`, `encodings_v2.parquet` and `dictionary_*.parquet` are written by
`uv run generate.py` with pyarrow. The tests compute the expected values with the same formulas.

The other files are copied unchanged from
[apache/parquet-testing](https://github.com/apache/parquet-testing/tree/dd09f3582a7aa86ad6cc6d8445972c845b7b9698/data)
at commit `dd09f3582a7a`, under the Apache License 2.0. Their contents are described in that
repository's `data/README.md`.
