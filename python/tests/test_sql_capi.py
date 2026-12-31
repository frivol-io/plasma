import ctypes
import json
import threading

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


def open_result(lib, query, files=(), memory_limit=0):
    request = json.dumps({"query": query, "files": [{"name": n, "path": str(p)} for n, p in files], "tables": [], "memory_limit": memory_limit}).encode()
    handle = ctypes.c_uint64()
    error = ctypes.create_string_buffer(1024)
    failed = lib.plasma_sql_open(request, len(request), None, 0, None, 0, ctypes.byref(handle), error, len(error))
    assert failed == 0, error.value
    return handle.value


def open_stream(lib, handle):
    stream = (ctypes.c_uint64 * 5)()
    error = ctypes.create_string_buffer(1024)
    failed = lib.plasma_result_stream(handle, ctypes.addressof(stream), error, len(error))
    if failed:
        raise ValueError(error.raw[:failed].decode())
    return stream


def rows_of(lib, handle):
    rows = ctypes.c_uint64()
    error = ctypes.create_string_buffer(1024)
    failed = lib.plasma_result_rows(handle, ctypes.byref(rows), error, len(error))
    if failed:
        raise ValueError(error.raw[:failed].decode())
    return rows.value


def test_a_result_as_an_arrow_stream(lib, tmp_path):
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"a": range(300_000)}), path, row_group_size=50_000)
    handle = open_result(lib, "SELECT a, a % 7 AS b FROM t", files=[("t", path)])
    stream = open_stream(lib, handle)
    reader = pa.RecordBatchReader._import_from_c(ctypes.addressof(stream))
    assert reader.schema.names == ["a", "b"]
    batches = list(reader)
    assert len(batches) > 1
    table = pa.Table.from_batches(batches)
    assert sorted(table["a"].to_pylist()) == list(range(300_000))
    assert all(r["b"] == r["a"] % 7 for r in table.slice(0, 1000).to_pylist())


def test_an_arrow_stream_without_rows_keeps_the_columns(lib):
    stream = open_stream(lib, open_result(lib, "SELECT 1 AS one WHERE false"))
    table = pa.RecordBatchReader._import_from_c(ctypes.addressof(stream)).read_all()
    assert table.schema.names == ["one"] and table.num_rows == 0


def test_releasing_an_arrow_stream_closes_the_result(lib):
    handle = open_result(lib, "SELECT 1 AS one")
    stream = open_stream(lib, handle)
    assert rows_of(lib, handle) == 1
    RELEASE(stream[3])(ctypes.addressof(stream))
    assert stream[3] == 0
    with pytest.raises(ValueError, match="is not an open result"):
        rows_of(lib, handle)
    with pytest.raises(ValueError, match="is not an open result"):
        open_stream(lib, handle)


def test_an_error_while_an_arrow_stream_is_read_has_its_message(lib, tmp_path):
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"a": [1] * 299_999 + [0]}), path, row_group_size=50_000)
    stream = open_stream(lib, open_result(lib, "SELECT 1 / a AS x FROM t", files=[("t", path)]))
    with pytest.raises(OSError, match="division by zero"):
        pa.RecordBatchReader._import_from_c(ctypes.addressof(stream)).read_all()


def test_an_arrow_stream_needs_a_place_to_go(lib):
    handle = open_result(lib, "SELECT 1 AS one")
    error = ctypes.create_string_buffer(1024)
    assert lib.plasma_result_stream(handle, 0, error, len(error)) > 0
    assert b"out_stream is NULL" in error.value
    lib.plasma_result_close(handle)


def error_code(lib, function, request):
    request = json.dumps(request).encode()
    rows = ctypes.c_uint64()
    error = ctypes.create_string_buffer(1024)
    if function == "plasma_sql_open":
        failed = lib.plasma_sql_open(request, len(request), None, 0, None, 0, ctypes.byref(rows), error, len(error))
    else:
        failed = getattr(lib, function)(request, len(request), ctypes.byref(rows), error, len(error))
    assert failed, "the call worked"
    return lib.plasma_last_error_code()


def test_the_code_of_each_kind_of_error(lib, tmp_path):
    def query(sql, files=()):
        return error_code(lib, "plasma_sql_open", {"query": sql, "files": list(files), "tables": []})

    assert error_code(lib, "plasma_sql_open", {}) == 1
    assert query("SELEC 1") == 2
    assert query("SELECT nope FROM nothing") == 2
    assert query("SELECT 1", [{"name": "t", "path": str(tmp_path / "missing.csv")}]) == 6


def test_the_code_of_an_error_while_a_result_is_read(lib, tmp_path):
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"a": [1] * 299_999 + [0]}), path, row_group_size=50_000)
    handle = open_result(lib, "SELECT 1 / a AS x FROM t", files=[("t", path)])
    with pytest.raises(ValueError, match="division by zero"):
        rows_of(lib, handle)
    assert lib.plasma_last_error_code() == 5
    lib.plasma_result_close(handle)
    with pytest.raises(ValueError, match="is not an open result"):
        rows_of(lib, handle)
    assert lib.plasma_last_error_code() == 1


def test_the_codes_of_a_session(lib, tmp_path):
    request = json.dumps({"dir": str(tmp_path), "files": [], "memory_limit": 0}).encode()
    session = ctypes.c_uint64()
    error = ctypes.create_string_buffer(1024)
    assert lib.plasma_session_open(request, len(request), ctypes.byref(session), error, len(error)) == 0, error.value
    statement = {"session": session.value, "bind": 0, "stream": 0}
    assert error_code(lib, "plasma_session_exec", {**statement, "sql": "DROP VIEW v"}) == 3
    create = json.dumps({**statement, "sql": "CREATE VIEW v AS SELECT 1 AS one"}).encode()
    rows = ctypes.c_uint64()
    assert lib.plasma_session_exec(create, len(create), ctypes.byref(rows), error, len(error)) == 0, error.value
    assert error_code(lib, "plasma_session_exec", {**statement, "sql": "CREATE VIEW v AS SELECT 2 AS two"}) == 4
    lib.plasma_session_close(session)


def test_the_error_code_belongs_to_the_thread(lib):
    assert error_code(lib, "plasma_sql_open", {}) == 1
    seen = []

    def other():
        lib.blood_thread_enter()
        seen.append(lib.plasma_last_error_code())

    thread = threading.Thread(target=other)
    thread.start()
    thread.join()
    assert seen == [0]
    assert lib.plasma_last_error_code() == 1
