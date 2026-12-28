# Test files

`encodings_v1.parquet`, `encodings_v2.parquet` and `dictionary_*.parquet` are written by
`uv run generate.py` with pyarrow. The tests compute the expected values with the same formulas.
`nested_v10.parquet`, `nested_v20.parquet` and `nested_dict.parquet` (lists, structs and nested
lists, in data page v1, v2 and dictionary-encoded) are written by `uv run generate_nested.py`, and
the test in `file_tests.blood` checks them against DuckDB's reading of the same files.

`maps_v10.parquet` and `maps_v20.parquet` are written by `uv run generate_maps.py`. The expected values
in `file_tests.blood` are the rows in that script, which DuckDB reads the same way.

`nested_batches.parquet` has nested columns with rows that go over the end of a page, and is written by
`uv run generate_batches.py`.

`page_index.parquet` has small pages, a page index and Bloom filters, and is written by
`uv run generate_index.py`.

`written_by_plasma.parquet` is written by Plasma. A test in `writer_tests.blood` compares it with what
the writer gives now, and `uv run check_written.py` checks it with pyarrow and DuckDB. When the writer
changes on purpose, write the new bytes from that test to the file and run the script again.
`nested_by_plasma.parquet` and `maps_by_plasma.parquet` are what Plasma writes for the rows of
`nested_v10.parquet` and `maps_v10.parquet`; the test is in `nested_write_tests.blood`.

The other files are copied unchanged from
[apache/parquet-testing](https://github.com/apache/parquet-testing/tree/dd09f3582a7aa86ad6cc6d8445972c845b7b9698/data)
at commit `dd09f3582a7a`, under the Apache License 2.0. Their contents are described in that
repository's `data/README.md`.
