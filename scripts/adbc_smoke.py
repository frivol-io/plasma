"""Build the ADBC driver (pkg/bindings/adbc) with Blood and smoke-test it.

Drives the driver's AdbcDriverInit entry point directly through ctypes (the same call the ADBC driver
manager makes), runs a SELECT, reads the Arrow C Stream result, and checks an error comes back. When
adbc_driver_manager is installed (uv run --no-sync --with adbc-driver-manager python scripts/adbc_smoke.py),
it also runs the same flow through the real driver manager.
"""

import ctypes
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SUFFIX = "dylib" if sys.platform == "darwin" else "so"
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


def ctypes_smoke(lib: ctypes.CDLL) -> None:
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
    print(f"{DRIVER}: AdbcDriverInit + SELECT via Arrow C Stream OK (ctypes)")


def manager_smoke() -> None:
    from adbc_driver_manager import dbapi

    with dbapi.connect(driver=str(DRIVER.resolve()), entrypoint="AdbcDriverInit") as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 + 1 AS two, 'hello' AS greeting")
            assert cursor.fetchall() == [(2, "hello")]
            cursor.execute("SELECT x, x * 2 AS y FROM (SELECT 1 AS x UNION ALL SELECT 2 UNION ALL SELECT 3) t ORDER BY x")
            table = cursor.fetch_record_batch().read_all()
            assert table.num_rows == 3
            assert table.column("y").to_pylist() == [2, 4, 6]
            try:
                cursor.execute("SELECT * FROM missing_table_xyz")
                raise SystemExit("a query over a missing table should fail")
            except Exception as error:
                assert "missing_table_xyz" in str(error), str(error)
    print(f"{DRIVER}: SELECT via adbc_driver_manager OK")


def main() -> None:
    build()
    lib = ctypes.CDLL(str(DRIVER.resolve()))
    ctypes_smoke(lib)
    try:
        import adbc_driver_manager  # noqa: F401
    except ImportError:
        print("note: adbc_driver_manager not installed; run with `uv run --no-sync --with adbc-driver-manager python scripts/adbc_smoke.py` for the driver-manager smoke")
    else:
        manager_smoke()


if __name__ == "__main__":
    main()
