import ctypes
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from plasma import _native

SCHEMA_SLOTS = 9
ARRAY_SLOTS = 10
RELEASE = ctypes.CFUNCTYPE(None, ctypes.c_void_p)


@pytest.fixture(scope="session")
def lib():
    return _native.library()


def address(fn):
    return ctypes.cast(fn, ctypes.c_void_p).value


def run_sql(lib, query, files=(), tables=(), memory_limit=0):
    names = [name for name, batch in tables]
    schemas = [(ctypes.c_uint64 * SCHEMA_SLOTS)() for _ in tables]
    arrays = [(ctypes.c_uint64 * ARRAY_SLOTS)() for _ in tables]
    for (_, batch), schema, array in zip(tables, schemas, arrays):
        batch._export_to_c(ctypes.addressof(array), ctypes.addressof(schema))
    schema_list = (ctypes.c_uint64 * len(tables))(*[ctypes.addressof(s) for s in schemas])
    array_list = (ctypes.c_uint64 * len(tables))(*[ctypes.addressof(a) for a in arrays])
    request = json.dumps({"query": query, "files": [{"name": n, "path": str(p)} for n, p in files], "tables": names, "memory_limit": memory_limit}).encode()
    out_schema = (ctypes.c_uint64 * SCHEMA_SLOTS)()
    out_array = (ctypes.c_uint64 * ARRAY_SLOTS)()
    error = ctypes.create_string_buffer(1024)
    failed = lib.plasma_sql(
        request,
        len(request),
        schema_list,
        len(tables),
        array_list,
        len(tables),
        ctypes.addressof(out_schema),
        ctypes.addressof(out_array),
        address(lib.plasma_arrow_release_schema),
        address(lib.plasma_arrow_release_array),
        error,
        len(error),
    )
    for schema, array in zip(schemas, arrays):
        if array[8]:
            RELEASE(array[8])(ctypes.addressof(array))
        if schema[7]:
            RELEASE(schema[7])(ctypes.addressof(schema))
    if failed:
        raise ValueError(error.raw[:failed].decode())
    return pa.RecordBatch._import_from_c(ctypes.addressof(out_array), ctypes.addressof(out_schema))


def test_query_over_arrow_batches(lib):
    first = pa.record_batch({"id": [1, 2], "city": ["Oslo", "Lima"]})
    second = pa.record_batch({"id": [3], "city": ["Oslo"]})
    out = run_sql(lib, "SELECT city, count(*) AS n FROM places GROUP BY city ORDER BY city", tables=[("places", first), ("places", second)])
    assert out.schema.names == ["city", "n"]
    assert out.column("city").to_pylist() == ["Lima", "Oslo"]
    assert out.column("n").to_pylist() == [1, 2]


def test_query_over_a_parquet_file(lib, tmp_path):
    path = tmp_path / "sales.parquet"
    pq.write_table(pa.table({"item": ["a", "b", "a"], "qty": [2, 5, 3]}), path)
    out = run_sql(lib, "SELECT item, sum(qty) AS total FROM sales GROUP BY item ORDER BY item", files=[("sales", path)])
    assert out.to_pydict() == {"item": ["a", "b"], "total": [5, 5]}


def test_empty_result_keeps_columns(lib):
    batch = pa.record_batch({"id": [1, 2]})
    out = run_sql(lib, "SELECT id FROM t WHERE id > 10", tables=[("t", batch)])
    assert out.num_rows == 0
    assert out.schema.names == ["id"]


def test_errors_are_messages(lib):
    with pytest.raises(ValueError, match="syntax error"):
        run_sql(lib, "SELEC 1")
    with pytest.raises(ValueError, match="cannot read"):
        run_sql(lib, "SELECT 1", files=[("gone", "/nonexistent/gone.csv")])


def test_grouped_aggregate_spills_under_memory_limit(lib):
    keys = pa.array(range(200_000), pa.int64())
    batch = pa.record_batch({"k": keys, "v": pa.array([i % 7 for i in range(200_000)], pa.int64())})
    query = "SELECT count(*) AS groups, sum(n) AS rows, sum(s) AS total FROM (SELECT k, count(*) AS n, sum(v) AS s FROM t GROUP BY k) x"
    free = run_sql(lib, query, tables=[("t", batch)])
    tight = run_sql(lib, query, tables=[("t", batch)], memory_limit=1 << 20)
    assert tight.to_pylist() == free.to_pylist()
    assert free.to_pylist() == [{"groups": 200_000, "rows": 200_000, "total": sum(i % 7 for i in range(200_000))}]


@pytest.mark.own_memory_limit
def test_query_over_memory_limit_names_the_limit(lib):
    batch = pa.record_batch({"k": pa.array(range(100_000), pa.int64())})
    with pytest.raises(ValueError, match="the query needs more memory than its limit of 1024 KiB"):
        run_sql(lib, "SELECT k FROM t ORDER BY k DESC", tables=[("t", batch)], memory_limit=1 << 20)


def test_query_without_memory_limit_runs_under_the_default(lib):
    batch = pa.record_batch({"k": pa.array(range(100_000), pa.int64())})
    query = "SELECT count(*) AS n FROM t GROUP BY k"
    defaulted = run_sql(lib, query, tables=[("t", batch)])
    explicit = run_sql(lib, query, tables=[("t", batch)], memory_limit=1 << 40)
    assert defaulted.num_rows == 100_000
    assert defaulted.to_pylist() == explicit.to_pylist()
