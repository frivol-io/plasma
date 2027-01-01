"""Build the ADBC driver (pkg/bindings/adbc) with Blood and smoke-test it.

Drives the driver's AdbcDriverInit entry point directly through ctypes (the same call the ADBC driver
manager makes), runs a SELECT, reads the Arrow C Stream result, checks an error comes back, and
exercises parameter binding (StatementBind/BindStream with $n and ? placeholders) and bulk ingest
(the adbc.ingest.* options with a bound batch). When adbc_driver_manager is installed
(uv run --no-sync --with adbc-driver-manager python scripts/adbc_smoke.py), it also runs the same
flow through the real driver manager.
"""

import ctypes
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SUFFIX = {"darwin": "dylib", "win32": "dll"}.get(sys.platform, "so")
DRIVER = ROOT / "build" / f"libplasma_adbc.{SUFFIX}"

ADBC_VERSION_1_1_0 = 1001000
ADBC_STATUS_OK = 0


class AdbcError(ctypes.Structure):
    _fields_ = [
        ("message", ctypes.c_char_p),
        ("vendor_code", ctypes.c_int32),
        ("sqlstate", ctypes.c_char * 5),
        ("release", ctypes.c_void_p),
        ("private_data", ctypes.c_void_p),
        ("private_driver", ctypes.c_void_p),
    ]


class AdbcOpaque(ctypes.Structure):
    """AdbcDatabase, AdbcConnection and AdbcStatement all have this layout."""

    _fields_ = [("private_data", ctypes.c_void_p), ("private_driver", ctypes.c_void_p)]


# The AdbcDriver function table, in declaration order of pkg/bindings/adbc/adbc.h.
ADBC_DRIVER_FIELDS = [
    "release", "DatabaseInit", "DatabaseNew", "DatabaseSetOption", "DatabaseRelease",
    "ConnectionCommit", "ConnectionGetInfo", "ConnectionGetObjects", "ConnectionGetTableSchema",
    "ConnectionGetTableTypes", "ConnectionInit", "ConnectionNew", "ConnectionSetOption",
    "ConnectionReadPartition", "ConnectionRelease", "ConnectionRollback",
    "StatementBind", "StatementBindStream", "StatementExecuteQuery", "StatementExecutePartitions",
    "StatementGetParameterSchema", "StatementNew", "StatementPrepare", "StatementRelease",
    "StatementSetOption", "StatementSetSqlQuery", "StatementSetSubstraitPlan",
    "ErrorGetDetailCount", "ErrorGetDetail", "ErrorFromArrayStream",
    "DatabaseGetOption", "DatabaseGetOptionBytes", "DatabaseGetOptionDouble", "DatabaseGetOptionInt",
    "DatabaseSetOptionBytes", "DatabaseSetOptionDouble", "DatabaseSetOptionInt",
    "ConnectionCancel", "ConnectionGetOption", "ConnectionGetOptionBytes", "ConnectionGetOptionDouble",
    "ConnectionGetOptionInt", "ConnectionGetStatistics", "ConnectionGetStatisticNames",
    "ConnectionSetOptionBytes", "ConnectionSetOptionDouble", "ConnectionSetOptionInt",
    "StatementCancel", "StatementExecuteSchema", "StatementGetOption", "StatementGetOptionBytes",
    "StatementGetOptionDouble", "StatementGetOptionInt", "StatementSetOptionBytes",
    "StatementSetOptionDouble", "StatementSetOptionInt",
]


class AdbcDriver(ctypes.Structure):
    _fields_ = [("private_data", ctypes.c_void_p), ("private_manager", ctypes.c_void_p)] + [
        (name, ctypes.c_void_p) for name in ADBC_DRIVER_FIELDS
    ]


GET_SCHEMA = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
GET_NEXT = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
GET_LAST_ERROR = ctypes.CFUNCTYPE(ctypes.c_char_p, ctypes.c_void_p)
STREAM_RELEASE = ctypes.CFUNCTYPE(None, ctypes.c_void_p)


class ArrowArrayStream(ctypes.Structure):
    _fields_ = [
        ("get_schema", GET_SCHEMA),
        ("get_next", GET_NEXT),
        ("get_last_error", GET_LAST_ERROR),
        ("release", STREAM_RELEASE),
        ("private_data", ctypes.c_void_p),
    ]


class ArrowSchema(ctypes.Structure):
    _fields_ = [
        ("format", ctypes.c_char_p),
        ("name", ctypes.c_char_p),
        ("metadata", ctypes.c_void_p),
        ("flags", ctypes.c_int64),
        ("n_children", ctypes.c_int64),
        ("children", ctypes.POINTER(ctypes.c_void_p)),
        ("dictionary", ctypes.c_void_p),
        ("release", ctypes.c_void_p),
        ("private_data", ctypes.c_void_p),
    ]


class ArrowArray(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_int64),
        ("null_count", ctypes.c_int64),
        ("offset", ctypes.c_int64),
        ("n_buffers", ctypes.c_int64),
        ("n_children", ctypes.c_int64),
        ("buffers", ctypes.POINTER(ctypes.c_void_p)),
        ("children", ctypes.POINTER(ctypes.c_void_p)),
        ("dictionary", ctypes.c_void_p),
        ("release", ctypes.c_void_p),
        ("private_data", ctypes.c_void_p),
    ]


STATUS_FN = ctypes.CFUNCTYPE(ctypes.c_uint8, ctypes.c_void_p, ctypes.POINTER(AdbcError))
DB_FN = ctypes.CFUNCTYPE(ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.POINTER(AdbcError))
DB_OPT_FN = ctypes.CFUNCTYPE(ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(AdbcError))
CONN_INIT_FN = ctypes.CFUNCTYPE(ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.POINTER(AdbcOpaque), ctypes.POINTER(AdbcError))
STMT_NEW_FN = ctypes.CFUNCTYPE(ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.POINTER(AdbcOpaque), ctypes.POINTER(AdbcError))
SET_QUERY_FN = ctypes.CFUNCTYPE(ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.c_char_p, ctypes.POINTER(AdbcError))
EXECUTE_FN = ctypes.CFUNCTYPE(ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.POINTER(ArrowArrayStream), ctypes.POINTER(ctypes.c_int64), ctypes.POINTER(AdbcError))
DRIVER_RELEASE_FN = ctypes.CFUNCTYPE(ctypes.c_uint8, ctypes.POINTER(AdbcDriver), ctypes.POINTER(AdbcError))
GET_INFO_FN = ctypes.CFUNCTYPE(
    ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.POINTER(ctypes.c_uint32), ctypes.c_size_t,
    ctypes.POINTER(ArrowArrayStream), ctypes.POINTER(AdbcError))
GET_OBJECTS_FN = ctypes.CFUNCTYPE(
    ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p,
    ctypes.c_char_p, ctypes.POINTER(ctypes.c_char_p), ctypes.c_char_p,
    ctypes.POINTER(ArrowArrayStream), ctypes.POINTER(AdbcError))
GET_TABLE_SCHEMA_FN = ctypes.CFUNCTYPE(
    ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
    ctypes.POINTER(ArrowSchema), ctypes.POINTER(AdbcError))
GET_TABLE_TYPES_FN = ctypes.CFUNCTYPE(
    ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.POINTER(ArrowArrayStream), ctypes.POINTER(AdbcError))
ADBC_STATUS_NOT_FOUND = 3


def build() -> None:
    DRIVER.parent.mkdir(exist_ok=True)
    subprocess.run(
        ["blood", "build", "plasma.adbc", "--emit", "cdylib", "-o", str(DRIVER)],
        cwd=ROOT,
        check=True,
    )


def error_text(error: AdbcError) -> str:
    text = error.message.decode(errors="replace") if error.message else "<no message>"
    if error.release:
        release = ctypes.CFUNCTYPE(None, ctypes.POINTER(AdbcError))(error.release)
        release(ctypes.byref(error))
    return text


def check(status: int, error: AdbcError, what: str) -> None:
    if status != ADBC_STATUS_OK:
        raise SystemExit(f"{what} failed with status {status}: {error_text(error)}")


def ctypes_smoke(lib: ctypes.CDLL, tmpdir: str) -> None:
    lib.AdbcDriverInit.restype = ctypes.c_uint8
    lib.AdbcDriverInit.argtypes = [ctypes.c_int, ctypes.POINTER(AdbcDriver), ctypes.POINTER(AdbcError)]
    lib.plasma_adbc_version.restype = ctypes.c_uint32
    lib.plasma_adbc_engine_abi.restype = ctypes.c_uint32

    driver = AdbcDriver()
    error = AdbcError()
    status = lib.AdbcDriverInit(ADBC_VERSION_1_1_0, ctypes.byref(driver), ctypes.byref(error))
    check(status, error, "AdbcDriverInit(1.1.0)")
    assert driver.release, "AdbcDriverInit did not fill the driver table"
    assert lib.plasma_adbc_version() >= 1
    assert lib.plasma_adbc_engine_abi() >= 1

    database = AdbcOpaque()
    check(DB_FN(driver.DatabaseNew)(ctypes.byref(database), ctypes.byref(error)), error, "DatabaseNew")
    check(DB_FN(driver.DatabaseInit)(ctypes.byref(database), ctypes.byref(error)), error, "DatabaseInit")
    check(DB_OPT_FN(driver.DatabaseSetOption)(ctypes.byref(database), b"uri", b"plasma://local", ctypes.byref(error)), error, "DatabaseSetOption(uri)")

    connection = AdbcOpaque()
    check(DB_FN(driver.ConnectionNew)(ctypes.byref(connection), ctypes.byref(error)), error, "ConnectionNew")
    check(CONN_INIT_FN(driver.ConnectionInit)(ctypes.byref(connection), ctypes.byref(database), ctypes.byref(error)), error, "ConnectionInit")
    check(DB_OPT_FN(driver.ConnectionSetOption)(ctypes.byref(connection), b"adbc.connection.autocommit", b"true", ctypes.byref(error)), error, "ConnectionSetOption(autocommit)")

    # Connection metadata: GetInfo, GetObjects, GetTableSchema, GetTableTypes. The uri directory holds
    # one Parquet table, so GetObjects lists it and GetTableSchema finds it.
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        pa = None
    if pa is not None:
        pq.write_table(pa.table({"id": [1, 2], "tag": ["x", "y"]}), pathlib.Path(tmpdir) / "smoke_t.parquet")
        database2 = AdbcOpaque()
        check(DB_FN(driver.DatabaseNew)(ctypes.byref(database2), ctypes.byref(error)), error, "DatabaseNew(2)")
        check(DB_FN(driver.DatabaseInit)(ctypes.byref(database2), ctypes.byref(error)), error, "DatabaseInit(2)")
        check(DB_OPT_FN(driver.DatabaseSetOption)(ctypes.byref(database2), b"uri", tmpdir.encode(), ctypes.byref(error)), error, "DatabaseSetOption(uri=tmpdir)")
        connection2 = AdbcOpaque()
        check(DB_FN(driver.ConnectionNew)(ctypes.byref(connection2), ctypes.byref(error)), error, "ConnectionNew(2)")
        check(CONN_INIT_FN(driver.ConnectionInit)(ctypes.byref(connection2), ctypes.byref(database2), ctypes.byref(error)), error, "ConnectionInit(2)")

        stream = ArrowArrayStream()
        check(GET_INFO_FN(driver.ConnectionGetInfo)(ctypes.byref(connection2), None, 0, ctypes.byref(stream), ctypes.byref(error)), error, "ConnectionGetInfo")
        schema = ArrowSchema()
        rc = stream.get_schema(ctypes.byref(stream), ctypes.byref(schema))
        assert rc == 0 and schema.format == b"+s" and schema.n_children == 2, "GetInfo schema is a struct of info_name and info_value"
        name_col = ctypes.cast(schema.children[0], ctypes.POINTER(ArrowSchema)).contents
        value_col = ctypes.cast(schema.children[1], ctypes.POINTER(ArrowSchema)).contents
        assert name_col.format == b"I" and value_col.format == b"+ud:0,1,2,3,4,5", "GetInfo columns"
        array = ArrowArray()
        rc = stream.get_next(ctypes.byref(stream), ctypes.byref(array))
        assert rc == 0 and array.release and array.length == 7 and array.n_children == 2, "GetInfo batch"
        union = ctypes.cast(array.children[1], ctypes.POINTER(ArrowArray)).contents
        assert union.n_buffers == 2 and union.n_children == 6, "GetInfo info_value is the dense union of the ADBC INFO_SCHEMA"
        array_release = ctypes.CFUNCTYPE(None, ctypes.POINTER(ArrowArray))(array.release)
        array_release(ctypes.byref(array))
        schema_release = ctypes.CFUNCTYPE(None, ctypes.POINTER(ArrowSchema))(schema.release)
        schema_release(ctypes.byref(schema))
        stream.release(ctypes.byref(stream))

        codes = (ctypes.c_uint32 * 2)(100, 101)
        stream = ArrowArrayStream()
        check(GET_INFO_FN(driver.ConnectionGetInfo)(ctypes.byref(connection2), codes, 2, ctypes.byref(stream), ctypes.byref(error)), error, "ConnectionGetInfo(codes)")
        array = ArrowArray()
        assert stream.get_next(ctypes.byref(stream), ctypes.byref(array)) == 0 and array.length == 2, "GetInfo(codes) returns only the asked codes"
        if array.release:
            ctypes.CFUNCTYPE(None, ctypes.POINTER(ArrowArray))(array.release)(ctypes.byref(array))
        stream.release(ctypes.byref(stream))

        stream = ArrowArrayStream()
        check(GET_OBJECTS_FN(driver.ConnectionGetObjects)(
            ctypes.byref(connection2), 0, None, None, None, None, None, ctypes.byref(stream), ctypes.byref(error)), error, "ConnectionGetObjects(all)")
        array = ArrowArray()
        assert stream.get_next(ctypes.byref(stream), ctypes.byref(array)) == 0 and array.release and array.length == 1, "GetObjects lists the one catalog"
        if array.release:
            ctypes.CFUNCTYPE(None, ctypes.POINTER(ArrowArray))(array.release)(ctypes.byref(array))
        stream.release(ctypes.byref(stream))

        stream = ArrowArrayStream()
        check(GET_TABLE_TYPES_FN(driver.ConnectionGetTableTypes)(ctypes.byref(connection2), ctypes.byref(stream), ctypes.byref(error)), error, "ConnectionGetTableTypes")
        array = ArrowArray()
        assert stream.get_next(ctypes.byref(stream), ctypes.byref(array)) == 0 and array.release and array.length == 2, "GetTableTypes lists table and view"
        if array.release:
            ctypes.CFUNCTYPE(None, ctypes.POINTER(ArrowArray))(array.release)(ctypes.byref(array))
        stream.release(ctypes.byref(stream))

        table_schema = ArrowSchema()
        check(GET_TABLE_SCHEMA_FN(driver.ConnectionGetTableSchema)(
            ctypes.byref(connection2), None, None, b"smoke_t", ctypes.byref(table_schema), ctypes.byref(error)), error, "ConnectionGetTableSchema(smoke_t)")
        assert table_schema.release and table_schema.n_children == 2, "GetTableSchema gives the columns of the table"
        ctypes.CFUNCTYPE(None, ctypes.POINTER(ArrowSchema))(table_schema.release)(ctypes.byref(table_schema))
        error = AdbcError()
        status = GET_TABLE_SCHEMA_FN(driver.ConnectionGetTableSchema)(
            ctypes.byref(connection2), None, None, b"no_such_table", ctypes.byref(ArrowSchema()), ctypes.byref(error))
        assert status == ADBC_STATUS_NOT_FOUND, f"a missing table is NOT_FOUND, got {status}: {error_text(error)}"

        check(STATUS_FN(driver.ConnectionRelease)(ctypes.byref(connection2), ctypes.byref(error)), error, "ConnectionRelease(2)")
        check(STATUS_FN(driver.DatabaseRelease)(ctypes.byref(database2), ctypes.byref(error)), error, "DatabaseRelease(2)")

    statement = AdbcOpaque()
    check(STMT_NEW_FN(driver.StatementNew)(ctypes.byref(connection), ctypes.byref(statement), ctypes.byref(error)), error, "StatementNew")
    check(SET_QUERY_FN(driver.StatementSetSqlQuery)(ctypes.byref(statement), b"SELECT 40 + 2 AS answer", ctypes.byref(error)), error, "StatementSetSqlQuery")
    check(STATUS_FN(driver.StatementPrepare)(ctypes.byref(statement), ctypes.byref(error)), error, "StatementPrepare")

    stream = ArrowArrayStream()
    rows = ctypes.c_int64(-1)
    check(EXECUTE_FN(driver.StatementExecuteQuery)(ctypes.byref(statement), ctypes.byref(stream), ctypes.byref(rows), ctypes.byref(error)), error, "StatementExecuteQuery")
    assert rows.value == -1, f"rows_affected should be unknown (-1), got {rows.value}"
    assert stream.release and stream.get_schema and stream.get_next, "ExecuteQuery did not fill the stream"

    schema = ArrowSchema()
    rc = stream.get_schema(ctypes.byref(stream), ctypes.byref(schema))
    assert rc == 0, f"get_schema failed: {stream.get_last_error(ctypes.byref(stream))}"
    assert schema.release, "get_schema produced no release callback"

    batches = []
    values = []
    while True:
        array = ArrowArray()
        rc = stream.get_next(ctypes.byref(stream), ctypes.byref(array))
        assert rc == 0, f"get_next failed: {stream.get_last_error(ctypes.byref(stream))}"
        if not array.release:
            break  # end of stream
        assert array.length == 1 and array.n_children == 1
        child = ctypes.cast(array.children[0], ctypes.POINTER(ArrowArray)).contents
        data = child.buffers[1]
        as_i32 = ctypes.cast(data, ctypes.POINTER(ctypes.c_int32)).contents.value
        as_i64 = ctypes.cast(data, ctypes.POINTER(ctypes.c_int64)).contents.value
        values.append(as_i32 if as_i32 == 42 else as_i64)
        array_release = ctypes.CFUNCTYPE(None, ctypes.POINTER(ArrowArray))(array.release)
        array_release(ctypes.byref(array))
        batches.append(array)
    assert values == [42], f"expected [42], got {values}"
    stream.release(ctypes.byref(stream))
    assert stream.private_data is None

    try:
        import pyarrow as pa

        stream2 = ArrowArrayStream()
        check(SET_QUERY_FN(driver.StatementSetSqlQuery)(ctypes.byref(statement), b"SELECT 40 + 2 AS answer, 'hi' AS tag", ctypes.byref(error)), error, "StatementSetSqlQuery(2)")
        check(EXECUTE_FN(driver.StatementExecuteQuery)(ctypes.byref(statement), ctypes.byref(stream2), ctypes.byref(rows), ctypes.byref(error)), error, "StatementExecuteQuery(2)")
        table = pa.RecordBatchReader._import_from_c(ctypes.addressof(stream2)).read_all()
        assert table.num_rows == 1
        assert table.schema.names == ["answer", "tag"], table.schema.names
        assert table.column("answer")[0].as_py() == 42
        assert table.column("tag")[0].as_py() == "hi"

        BIND_FN = ctypes.CFUNCTYPE(
            ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.POINTER(ArrowArray), ctypes.POINTER(ArrowSchema), ctypes.POINTER(AdbcError))
        BIND_STREAM_FN = ctypes.CFUNCTYPE(
            ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.POINTER(ArrowArrayStream), ctypes.POINTER(AdbcError))
        GET_PARAM_SCHEMA_FN = ctypes.CFUNCTYPE(
            ctypes.c_uint8, ctypes.POINTER(AdbcOpaque), ctypes.POINTER(ArrowSchema), ctypes.POINTER(AdbcError))

        # A parameterized query: a 3-row bound batch makes SELECT $1, $2 answer 3 rows.
        check(SET_QUERY_FN(driver.StatementSetSqlQuery)(ctypes.byref(statement), b"SELECT $1 AS a, $2 AS b ORDER BY a", ctypes.byref(error)), error, "StatementSetSqlQuery(params)")
        param_schema = ArrowSchema()
        check(GET_PARAM_SCHEMA_FN(driver.StatementGetParameterSchema)(ctypes.byref(statement), ctypes.byref(param_schema), ctypes.byref(error)), error, "StatementGetParameterSchema")
        assert param_schema.release and param_schema.n_children == 2, "two parameters -> two fields"
        ctypes.CFUNCTYPE(None, ctypes.POINTER(ArrowSchema))(param_schema.release)(ctypes.byref(param_schema))
        batch = pa.record_batch([pa.array([10, 20, 30], type=pa.int64()), pa.array(["x", "y", "z"])], names=["a", "b"])
        arr = ArrowArray()
        sch = ArrowSchema()
        batch._export_to_c(ctypes.addressof(arr), ctypes.addressof(sch))
        check(BIND_FN(driver.StatementBind)(ctypes.byref(statement), ctypes.byref(arr), ctypes.byref(sch), ctypes.byref(error)), error, "StatementBind")
        stream3 = ArrowArrayStream()
        check(EXECUTE_FN(driver.StatementExecuteQuery)(ctypes.byref(statement), ctypes.byref(stream3), ctypes.byref(rows), ctypes.byref(error)), error, "StatementExecuteQuery(bound)")
        table = pa.RecordBatchReader._import_from_c(ctypes.addressof(stream3)).read_all()
        assert table.to_pylist() == [{"a": 10, "b": "x"}, {"a": 20, "b": "y"}, {"a": 30, "b": "z"}], table.to_pylist()

        # The same through a bound stream.
        reader = pa.RecordBatchReader.from_batches(
            pa.schema([pa.field("a", pa.int64())]),
            [pa.record_batch([pa.array([5, 6, 7], type=pa.int64())], names=["a"])],
        )
        bound_stream = ArrowArrayStream()
        reader._export_to_c(ctypes.addressof(bound_stream))
        check(SET_QUERY_FN(driver.StatementSetSqlQuery)(ctypes.byref(statement), b"SELECT $1 AS a ORDER BY a", ctypes.byref(error)), error, "StatementSetSqlQuery(stream)")
        check(BIND_STREAM_FN(driver.StatementBindStream)(ctypes.byref(statement), ctypes.byref(bound_stream), ctypes.byref(error)), error, "StatementBindStream")
        stream4 = ArrowArrayStream()
        check(EXECUTE_FN(driver.StatementExecuteQuery)(ctypes.byref(statement), ctypes.byref(stream4), ctypes.byref(rows), ctypes.byref(error)), error, "StatementExecuteQuery(bound stream)")
        table = pa.RecordBatchReader._import_from_c(ctypes.addressof(stream4)).read_all()
        assert table.column("a").to_pylist() == [5, 6, 7], table.to_pylist()

        # Bulk ingest on a fresh statement of a fresh connection on the tmpdir: target table + bound
        # batch + ExecuteQuery(out=NULL).
        db3 = AdbcOpaque()
        check(DB_FN(driver.DatabaseNew)(ctypes.byref(db3), ctypes.byref(error)), error, "DatabaseNew(ingest)")
        check(DB_FN(driver.DatabaseInit)(ctypes.byref(db3), ctypes.byref(error)), error, "DatabaseInit(ingest)")
        check(DB_OPT_FN(driver.DatabaseSetOption)(ctypes.byref(db3), b"uri", tmpdir.encode(), ctypes.byref(error)), error, "DatabaseSetOption(uri=tmpdir, ingest)")
        ingest_conn = AdbcOpaque()
        check(DB_FN(driver.ConnectionNew)(ctypes.byref(ingest_conn), ctypes.byref(error)), error, "ConnectionNew(ingest)")
        check(CONN_INIT_FN(driver.ConnectionInit)(ctypes.byref(ingest_conn), ctypes.byref(db3), ctypes.byref(error)), error, "ConnectionInit(ingest)")
        ingest_stmt = AdbcOpaque()
        check(STMT_NEW_FN(driver.StatementNew)(ctypes.byref(ingest_conn), ctypes.byref(ingest_stmt), ctypes.byref(error)), error, "StatementNew(ingest)")
        check(DB_OPT_FN(driver.StatementSetOption)(ctypes.byref(ingest_stmt), b"adbc.ingest.target_table", b"smoke_ing", ctypes.byref(error)), error, "StatementSetOption(ingest target)")
        batch = pa.record_batch([pa.array([1, 2, 3], type=pa.int64())], names=["n"])
        arr = ArrowArray()
        sch = ArrowSchema()
        batch._export_to_c(ctypes.addressof(arr), ctypes.addressof(sch))
        check(BIND_FN(driver.StatementBind)(ctypes.byref(ingest_stmt), ctypes.byref(arr), ctypes.byref(sch), ctypes.byref(error)), error, "StatementBind(ingest)")
        ingested = ctypes.c_int64(0)
        check(EXECUTE_FN(driver.StatementExecuteQuery)(ctypes.byref(ingest_stmt), None, ctypes.byref(ingested), ctypes.byref(error)), error, "ExecuteQuery(NULL) ingests")
        assert ingested.value == 3, f"3 rows ingested, got {ingested.value}"
        check(SET_QUERY_FN(driver.StatementSetSqlQuery)(ctypes.byref(ingest_stmt), b"SELECT n FROM smoke_ing ORDER BY n", ctypes.byref(error)), error, "StatementSetSqlQuery(read back)")
        stream5 = ArrowArrayStream()
        check(EXECUTE_FN(driver.StatementExecuteQuery)(ctypes.byref(ingest_stmt), ctypes.byref(stream5), ctypes.byref(rows), ctypes.byref(error)), error, "ExecuteQuery(read back)")
        table = pa.RecordBatchReader._import_from_c(ctypes.addressof(stream5)).read_all()
        assert table.column("n").to_pylist() == [1, 2, 3], table.to_pylist()
        check(STATUS_FN(driver.StatementRelease)(ctypes.byref(ingest_stmt), ctypes.byref(error)), error, "StatementRelease(ingest)")
        check(STATUS_FN(driver.ConnectionRelease)(ctypes.byref(ingest_conn), ctypes.byref(error)), error, "ConnectionRelease(ingest)")
        check(STATUS_FN(driver.DatabaseRelease)(ctypes.byref(db3), ctypes.byref(error)), error, "DatabaseRelease(ingest)")
    except ImportError:
        print("note: pyarrow not installed, skipped the Arrow-import check of the stream")

    check(SET_QUERY_FN(driver.StatementSetSqlQuery)(ctypes.byref(statement), b"SELECT * FROM missing_table_xyz", ctypes.byref(error)), error, "StatementSetSqlQuery(bad)")
    error = AdbcError()
    status = EXECUTE_FN(driver.StatementExecuteQuery)(ctypes.byref(statement), ctypes.byref(ArrowArrayStream()), ctypes.byref(rows), ctypes.byref(error))
    assert status != ADBC_STATUS_OK, "a query over a missing table should fail"
    assert "missing_table_xyz" in error_text(error), error_text(error)

    check(STATUS_FN(driver.StatementRelease)(ctypes.byref(statement), ctypes.byref(error)), error, "StatementRelease")
    check(STATUS_FN(driver.ConnectionRelease)(ctypes.byref(connection), ctypes.byref(error)), error, "ConnectionRelease")
    check(STATUS_FN(driver.DatabaseRelease)(ctypes.byref(database), ctypes.byref(error)), error, "DatabaseRelease")
    check(DRIVER_RELEASE_FN(driver.release)(ctypes.byref(driver), ctypes.byref(error)), error, "driver release")
    print(f"{DRIVER}: AdbcDriverInit + SELECT + bind/ingest via Arrow C Stream OK (ctypes)")


def manager_smoke() -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq
    from adbc_driver_manager import dbapi

    with tempfile.TemporaryDirectory() as tmp:
        pq.write_table(pa.table({"id": [1, 2], "tag": ["x", "y"]}), pathlib.Path(tmp) / "smoke_t.parquet")
        with dbapi.connect(driver=str(DRIVER.resolve()), entrypoint="AdbcDriverInit", db_kwargs={"uri": tmp}) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 + 1 AS two, 'hello' AS greeting")
                assert cursor.fetchall() == [(2, "hello")]
                cursor.execute("SELECT x, x * 2 AS y FROM (SELECT 1 AS x UNION ALL SELECT 2 UNION ALL SELECT 3) t ORDER BY x")
                table = cursor.fetch_record_batch().read_all()
                assert table.num_rows == 3
                assert table.column("y").to_pylist() == [2, 4, 6]
                # the uri directory's Parquet file is a table: queries read it and metadata lists it
                cursor.execute("SELECT count(*) AS n FROM smoke_t")
                assert cursor.fetchall() == [(2,)]
                try:
                    cursor.execute("SELECT * FROM missing_table_xyz")
                    raise SystemExit("a query over a missing table should fail")
                except Exception as error:
                    assert "missing_table_xyz" in str(error), str(error)

            info = connection.adbc_get_info()
            assert info["driver_name"] == "plasma"
            assert info["vendor_name"] == "Plasma"
            assert info["driver_version"] == "0.0.0"
            assert info["driver_adbc_version"] == "1.1.0"
            assert info.get("vendor_sql", info.get(3)) is True
            assert info.get("vendor_substrait", info.get(4)) is False

            objects = connection.adbc_get_objects(depth="all").read_all().to_pylist()
            catalogs = [obj["catalog_name"] for obj in objects]
            assert catalogs == ["plasma"], catalogs
            tables = [
                (schema["db_schema_name"], t["table_name"], t["table_type"])
                for obj in objects for schema in obj["catalog_db_schemas"] for t in schema["db_schema_tables"]
            ]
            assert tables == [("public", "smoke_t", "table")], tables
            columns = [
                (c["column_name"], c["ordinal_position"], c["xdbc_type_name"])
                for obj in objects for schema in obj["catalog_db_schemas"]
                for t in schema["db_schema_tables"] for c in t["table_columns"]
            ]
            assert columns == [("id", 1, "bigint"), ("tag", 2, "text")], columns

            assert connection.adbc_get_objects(depth="catalogs").read_all().to_pylist()[0]["catalog_db_schemas"] is None
            filtered = connection.adbc_get_objects(depth="tables", table_name_filter="smoke_%").read_all().to_pylist()
            names = [t["table_name"] for obj in filtered for s in obj["catalog_db_schemas"] for t in s["db_schema_tables"]]
            assert names == ["smoke_t"], names

            schema = connection.adbc_get_table_schema("smoke_t")
            assert schema.names == ["id", "tag"], schema.names
            assert str(schema.field("id").type) == "int64"
            try:
                connection.adbc_get_table_schema("no_such_table")
                raise SystemExit("GetTableSchema of a missing table should fail")
            except Exception as error:
                assert getattr(error, "status_code", None) is not None
                assert "NOT_FOUND" in str(error), str(error)

            types = connection.adbc_get_table_types()
            types = types.read_all().to_pylist() if hasattr(types, "read_all") else types
            flat = [row["table_type"] if isinstance(row, dict) else row for row in types]
            assert flat == ["table", "view"], types
            # Parameterized queries: Bind a batch and run SELECT $1, $2 (one row per bound row), ? style,
            # and a bound stream; GetParameterSchema reports one field per parameter.
            import adbc_driver_manager

            def read(handle):
                return pa.RecordBatchReader._import_from_c(handle.address).read_all()

            stmt = adbc_driver_manager.AdbcStatement(connection.adbc_connection)
            stmt.set_sql_query("SELECT $1 AS a, $2 AS b ORDER BY a")
            handle = stmt.get_parameter_schema()
            assert pa.Schema._import_from_c(handle.address).names == ["param1", "param2"]
            stmt.bind(pa.record_batch(
                [pa.array([10, 20, 30], type=pa.int64()), pa.array(["x", "y", "z"])], names=["a", "b"]))
            assert read(stmt.execute_query()[0]).to_pylist() == [
                {"a": 10, "b": "x"}, {"a": 20, "b": "y"}, {"a": 30, "b": "z"}]
            stmt.set_sql_query("SELECT tag FROM smoke_t WHERE id = ?")
            stmt.bind(pa.record_batch([pa.array([2], type=pa.int64())], names=["id"]))
            assert read(stmt.execute_query()[0]).to_pylist() == [{"tag": "y"}]
            reader = pa.RecordBatchReader.from_batches(
                pa.schema([pa.field("a", pa.int64())]),
                [pa.record_batch([pa.array([5, 6, 7], type=pa.int64())], names=["a"])])
            stmt.set_sql_query("SELECT $1 AS a ORDER BY a")
            stmt.bind_stream(reader)
            assert read(stmt.execute_query()[0]).column("a").to_pylist() == [5, 6, 7]
            stmt.close()

            # DDL/DML through ExecuteUpdate, then bulk ingest (target table + bound data).
            stmt = adbc_driver_manager.AdbcStatement(connection.adbc_connection)
            stmt.set_sql_query("CREATE TABLE smoke_ctas AS SELECT id * 10 AS ten FROM smoke_t ORDER BY id")
            assert stmt.execute_update() == 2
            stmt.set_sql_query("INSERT INTO smoke_ctas VALUES (100)")
            assert stmt.execute_update() == 1
            stmt.set_sql_query("SELECT ten FROM smoke_ctas ORDER BY ten")
            assert read(stmt.execute_query()[0]).column("ten").to_pylist() == [10, 20, 100]
            stmt.close()

            ingest = adbc_driver_manager.AdbcStatement(connection.adbc_connection)
            ingest.set_options(**{"adbc.ingest.target_table": "smoke_ing"})
            ingest.bind(pa.record_batch([pa.array([1, 2, 3], type=pa.int64())], names=["n"]))
            assert ingest.execute_update() == 3
            ingest.set_options(**{"adbc.ingest.target_table": "smoke_ing", "adbc.ingest.mode": "adbc.ingest.mode.append"})
            ingest.bind(pa.record_batch([pa.array([4], type=pa.int64())], names=["n"]))
            assert ingest.execute_update() == 1
            ingest.set_sql_query("SELECT n FROM smoke_ing ORDER BY n")
            assert read(ingest.execute_query()[0]).column("n").to_pylist() == [1, 2, 3, 4]
            ingest.close()


    print(f"{DRIVER}: SELECT, metadata, bind/ingest via adbc_driver_manager OK")


def main() -> None:
    build()
    lib = ctypes.CDLL(str(DRIVER.resolve()))
    with tempfile.TemporaryDirectory() as tmpdir:
        ctypes_smoke(lib, tmpdir)
    try:
        import adbc_driver_manager  # noqa: F401
    except ImportError:
        print("note: adbc_driver_manager not installed; run with `uv run --no-sync --with adbc-driver-manager python scripts/adbc_smoke.py` for the driver-manager smoke")
    else:
        manager_smoke()


if __name__ == "__main__":
    main()
