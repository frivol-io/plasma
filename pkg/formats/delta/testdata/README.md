# Test files for `plasma.formats.delta`

`uv run generate.py` writes all files here. `classic.parquet` is a checkpoint of version 2 of a small table,
`part_1.parquet` and `part_2.parquet` are the same checkpoint in two parts, and `v2.parquet` is the same as a
v2 checkpoint with the sidecar files `side_1.parquet` and `side_2.parquet`.
`vectors.parquet` is a checkpoint with deletion vectors. `rows.parquet` is a data file, and
`mapped.parquet` is one with field ids, also below its nested columns.

The tables of [Delta Acceptance Testing](https://github.com/delta-incubator/dat) have no license, so they are
not in this repository. `tests/delta/dat.py` downloads them.
