"""Probe the ADBC driver against the feature areas of the ADBC validation suite.

Builds the driver (pkg/bindings/adbc), loads it through adbc_driver_manager, and exercises the
areas the ADBC validation suite (https://github.com/adbc-drivers/validation) covers: database and
connection options, connection metadata (GetInfo/GetObjects/GetTableSchema/GetTableTypes/ReadPartition/
GetStatistics), transactions, statement bind/ingest/partitions/Substrait/options/cancel, error
reporting, and a round trip of every SQL type the suite's type queries use. Prints a markdown table
of what works and what is still a gap (the full suite is not vendored yet; this probe is the gap list).

Run with the driver manager and pyarrow available:

    uv run --no-sync --with adbc-driver-manager --with pyarrow python scripts/adbc_validation.py
"""

import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SUFFIX = "dylib" if sys.platform == "darwin" else "so"
DRIVER = ROOT / "build" / f"libplasma_adbc.{SUFFIX}"


def build() -> None:
    DRIVER.parent.mkdir(exist_ok=True)
    subprocess.run(
        ["blood", "build", "plasma.adbc", "--emit", "cdylib", "-o", str(DRIVER)],
        cwd=ROOT,
        check=True,
    )


def probe(fn, *args, expect_not_found=False, **kwargs):
    """Run one ADBC call; return (ok, detail). Unknown options must answer NOT_FOUND, so with
    expect_not_found a NOT_FOUND error counts as the supported behaviour."""
    try:
        fn(*args, **kwargs)
    except Exception as error:  # adbc_driver_manager maps AdbcStatusCode to exception classes
        message = str(error).replace("\n", " ")[:120]
        if expect_not_found and "NOT_FOUND" in message:
            return True, f"OK (NOT_FOUND as required): {message}"
        return False, f"{type(error).__name__}: {message}"
    return True, "OK"


def consume(handle) -> str:
    """Read a metadata stream/schema handle to a short description."""
    import pyarrow as pa

    if hasattr(pa, "RecordBatchReader"):
        reader = pa.RecordBatchReader._import_from_c(handle.address)
        table = reader.read_all()
        return f"{table.num_rows} rows, {table.schema.names}"
    return "OK"


def read_table(handle):
    """Read a metadata stream handle to a pyarrow Table."""
    import pyarrow as pa

    return pa.RecordBatchReader._import_from_c(handle.address).read_all()


# One SELECT per SQL type the validation suite's type queries cover, with the Arrow type it should come back as.
TYPE_QUERIES = [
    ("boolean", "SELECT true AS v", "bool"),
    ("int8", "SELECT CAST(1 AS tinyint) AS v", "int8"),
    ("int16", "SELECT CAST(1 AS smallint) AS v", "int16"),
    ("int32", "SELECT CAST(1 AS integer) AS v", "int32"),
    ("int64", "SELECT CAST(1 AS bigint) AS v", "int64"),
    ("uint8", "SELECT CAST(1 AS utinyint) AS v", "uint8"),
    ("uint16", "SELECT CAST(1 AS usmallint) AS v", "uint16"),
    ("uint32", "SELECT CAST(1 AS uinteger) AS v", "uint32"),
    ("uint64", "SELECT CAST(1 AS ubigint) AS v", "uint64"),
    ("float32", "SELECT CAST(1.5 AS real) AS v", "float"),
    ("float64", "SELECT CAST(1.5 AS double precision) AS v", "double"),
    ("decimal(10,2)", "SELECT CAST(1.5 AS decimal(10, 2)) AS v", "decimal128(10, 2)"),
    ("string", "SELECT 'abc' AS v", "string_view"),
    ("binary", "SELECT X'616263' AS v", "binary_view"),
    ("date32", "SELECT DATE '2024-01-02' AS v", "date32[day]"),
    ("time", "SELECT TIME '12:34:56.789' AS v", "time64[us]"),
    ("timestamp", "SELECT TIMESTAMP '2024-01-02 03:04:05.789' AS v", "timestamp[us]"),
    ("timestamptz", "SELECT TIMESTAMPTZ '2024-01-02 03:04:05.789+00' AS v", "timestamp[us, tz=UTC]"),
    ("duration", "SELECT INTERVAL '1 day 02:03:04' AS v", "duration[us]"),
    ("list", "SELECT [1, 2, 3] AS v", "list<item: int64>"),
]


def probe_types(cursor) -> list[tuple[str, bool, str]]:
    import pyarrow as pa  # noqa: F401

    rows = []
    for name, query, expected in TYPE_QUERIES:
        ok, detail = probe(cursor.execute, query)
        if not ok:
            rows.append((name, False, detail))
            continue
        try:
            table = cursor.fetch_record_batch().read_all()
            actual = str(table.schema.field("v").type)
            value = table.column("v")[0].as_py()
            note = "" if actual == expected else f" (want {expected})"
            rows.append((name, actual == expected, f"{actual} = {value!r}{note}"))
        except Exception as error:
            rows.append((name, False, f"{type(error).__name__}: {str(error)[:100]}"))
    return rows


def main() -> None:
    build()

    import adbc_driver_manager
    import pyarrow as pa

    results: list[tuple[str, str, bool, str]] = []

    with tempfile.TemporaryDirectory() as tmp:
        # One Parquet file in the uri directory: it is a table of the connection, so the metadata
        # probes have something to list and describe.
        import pyarrow.parquet as pq
        pq.write_table(pa.table({"id": [1, 2], "tag": ["x", "y"]}), pathlib.Path(tmp) / "probe_t.parquet")
        database = adbc_driver_manager.AdbcDatabase(driver=str(DRIVER.resolve()))
        results.append(("database", "SetOption(uri)", *probe(database.set_options, uri=tmp)))
        results.append(("database", "SetOption(username/password)", *probe(database.set_options, username="u", password="p")))
        results.append(("database", "SetOption(unknown) -> NOT_FOUND", *probe(database.set_options, expect_not_found=True, **{"adbc.fake.option": "1"})))
        results.append(("database", "GetOption(uri)", *probe(database.get_option, "uri")))

        connection = adbc_driver_manager.AdbcConnection(database)
        results.append(("connection", "SetOption(autocommit/readonly)",
                        *probe(connection.set_options, **{"adbc.connection.autocommit": "true", "adbc.connection.readonly": "false"})))
        def info_probe():
            table = read_table(connection.get_info())
            values = {int(row["info_name"]): row["info_value"] for row in table.to_pylist()}
            assert values[0] == "Plasma" and values[100] == "plasma" and values[103] == "1.1.0", values
            assert values[3] is True and values[4] is False, values
            return f"{table.num_rows} infos, driver_name={values[100]!r}, adbc={values[103]!r}"

        results.append(("connection", "GetInfo()", *probe(info_probe)))

        def info_codes_probe():
            table = read_table(connection.get_info([100, 101]))
            codes = sorted(int(row["info_name"]) for row in table.to_pylist())
            assert codes == [100, 101], codes
            return f"only the asked codes: {codes}"

        results.append(("connection", "GetInfo(codes)", *probe(info_codes_probe)))

        def objects_probe():
            table = read_table(connection.get_objects(depth=adbc_driver_manager.GetObjectsDepth.ALL))
            rows = table.to_pylist()
            assert [obj["catalog_name"] for obj in rows] == ["plasma"], rows
            tables = [
                (schema["db_schema_name"], t["table_name"], t["table_type"])
                for obj in rows for schema in obj["catalog_db_schemas"] for t in schema["db_schema_tables"]
            ]
            assert tables == [("public", "probe_t", "table")], tables
            columns = [
                (c["column_name"], c["ordinal_position"], c["xdbc_type_name"])
                for obj in rows for schema in obj["catalog_db_schemas"]
                for t in schema["db_schema_tables"] for c in t["table_columns"]
            ]
            assert columns == [("id", 1, "bigint"), ("tag", 2, "text")], columns
            return f"1 catalog, tables={tables}"

        results.append(("connection", "GetObjects(depth=all)", *probe(objects_probe)))

        def objects_depth_probe():
            catalogs = read_table(connection.get_objects(depth=adbc_driver_manager.GetObjectsDepth.CATALOGS)).to_pylist()
            assert catalogs[0]["catalog_db_schemas"] is None, catalogs
            tables = read_table(connection.get_objects(depth=adbc_driver_manager.GetObjectsDepth.TABLES)).to_pylist()
            listed = [t for obj in tables for s in obj["catalog_db_schemas"] for t in s["db_schema_tables"]]
            assert listed and all(t["table_columns"] is None for t in listed), listed
            return "depth catalogs/tables null the deeper levels"

        results.append(("connection", "GetObjects(depth variants)", *probe(objects_depth_probe)))

        def objects_filter_probe():
            rows = read_table(connection.get_objects(
                depth=adbc_driver_manager.GetObjectsDepth.TABLES, table_name="probe_%")).to_pylist()
            names = [t["table_name"] for obj in rows for s in obj["catalog_db_schemas"] for t in s["db_schema_tables"]]
            assert names == ["probe_t"], names
            none = read_table(connection.get_objects(
                depth=adbc_driver_manager.GetObjectsDepth.TABLES, catalog="no_such_catalog")).to_pylist()
            assert none == [], none
            return "pattern and catalog filters work"

        results.append(("connection", "GetObjects(filters)", *probe(objects_filter_probe)))

        def table_schema_probe():
            import pyarrow as pa

            handle = connection.get_table_schema(None, None, "probe_t")
            schema = pa.Schema._import_from_c(handle.address)
            assert schema.names == ["id", "tag"], schema.names
            assert str(schema.field("id").type) == "int64"
            return f"schema of probe_t: {schema.names}"

        results.append(("connection", "GetTableSchema", *probe(table_schema_probe)))
        results.append(("connection", "GetTableSchema(missing) -> NOT_FOUND",
                        *probe(connection.get_table_schema, None, None, "no_such_table_xyz", expect_not_found=True)))

        def table_types_probe():
            table = read_table(connection.get_table_types())
            values = [row["table_type"] if isinstance(row, dict) else row for row in table.to_pylist()]
            assert values == ["table", "view"], values
            return f"{values}"

        results.append(("connection", "GetTableTypes", *probe(table_types_probe)))
        results.append(("connection", "ReadPartition", *probe(lambda: consume(connection.read_partition(b"\x00")))))
        results.append(("connection", "GetStatistics", *probe(lambda: consume(connection.get_statistics()))))
        results.append(("connection", "Commit", *probe(connection.commit)))
        results.append(("connection", "Rollback", *probe(connection.rollback)))
        results.append(("connection", "Cancel", *probe(connection.cancel)))

        statement = adbc_driver_manager.AdbcStatement(connection)
        results.append(("statement", "SetSqlQuery + Prepare", *probe(statement.set_sql_query, "SELECT 1"), ))
        results.append(("statement", "Prepare", *probe(statement.prepare)))
        results.append(("statement", "ExecuteQuery (SELECT)", *probe(lambda: consume(statement.execute_query()[0]))))

        def update_probe():
            statement.set_sql_query("CREATE TABLE probe_ctas AS SELECT id * 10 AS ten FROM probe_t ORDER BY id")
            n = statement.execute_update()
            assert n == 2, n
            statement.set_sql_query("INSERT INTO probe_ctas VALUES (100)")
            n = statement.execute_update()
            assert n == 1, n
            statement.set_sql_query("SELECT ten FROM probe_ctas ORDER BY ten")
            table = read_table(statement.execute_query()[0])
            assert table.column("ten").to_pylist() == [10, 20, 100], table.to_pylist()
            return f"rows_affected 2 then 1, table reads back {[10, 20, 100]}"

        results.append(("statement", "ExecuteUpdate (CREATE TABLE AS / INSERT)", *probe(update_probe)))

        def param_schema_probe():
            statement.set_sql_query("SELECT $1, $2, ?")
            handle = statement.get_parameter_schema()
            schema = pa.Schema._import_from_c(handle.address)
            assert len(schema) == 2 and schema.names == ["param1", "param2"], schema
            return f"{len(schema)} fields, {schema.names}"

        results.append(("statement", "GetParameterSchema", *probe(param_schema_probe)))

        def bind_probe():
            statement.set_sql_query("SELECT $1 AS a, $2 AS b ORDER BY a")
            statement.bind(pa.record_batch(
                [pa.array([10, 20, 30], type=pa.int64()), pa.array(["x", "y", "z"])],
                names=["a", "b"],
            ))
            table = read_table(statement.execute_query()[0])
            assert table.to_pylist() == [{"a": 10, "b": "x"}, {"a": 20, "b": "y"}, {"a": 30, "b": "z"}], table.to_pylist()
            # ? style, against a table of the uri directory
            statement.set_sql_query("SELECT tag FROM probe_t WHERE id = ?")
            statement.bind(pa.record_batch([pa.array([2], type=pa.int64())], names=["id"]))
            assert read_table(statement.execute_query()[0]).to_pylist() == [{"tag": "y"}]
            return "3-row bind gives 3 rows; ? works in WHERE"

        results.append(("statement", "Bind + ExecuteQuery (parameters)", *probe(bind_probe)))

        def bind_mismatch_probe():
            statement.set_sql_query("SELECT $1, $2")
            statement.bind(pa.record_batch([pa.array([1], type=pa.int64())], names=["a"]))
            try:
                statement.execute_query()
            except Exception as error:
                assert "parameter $2" in str(error), error
                return f"NOT_IMPLEMENTED-free error: {str(error)[:70]}"
            raise AssertionError("a parameter count mismatch must fail")

        results.append(("statement", "Bind param-count mismatch errors", *probe(bind_mismatch_probe)))

        def bind_stream_probe():
            statement.set_sql_query("SELECT $1 AS a ORDER BY a")
            reader = pa.RecordBatchReader.from_batches(
                pa.schema([pa.field("a", pa.int64())]),
                [pa.record_batch([pa.array([5, 6, 7], type=pa.int64())], names=["a"])],
            )
            statement.bind_stream(reader)
            table = read_table(statement.execute_query()[0])
            assert table.column("a").to_pylist() == [5, 6, 7], table.to_pylist()
            return "stream of 3 rows gives 3 rows"

        results.append(("statement", "BindStream + ExecuteQuery (parameters)", *probe(bind_stream_probe)))

        def ingest_probe():
            ingest = adbc_driver_manager.AdbcStatement(connection)
            ingest.set_options(**{"adbc.ingest.target_table": "probe_ing"})
            ingest.bind(pa.record_batch([pa.array([1, 2, 3], type=pa.int64())], names=["n"]))
            n = ingest.execute_update()
            assert n == 3, n
            ingest.set_sql_query("SELECT n FROM probe_ing ORDER BY n")
            assert read_table(ingest.execute_query()[0]).column("n").to_pylist() == [1, 2, 3]
            ingest.close()
            return "create mode: 3 rows, table reads back"

        results.append(("statement", "Ingest: Bind + ExecuteUpdate (create)", *probe(ingest_probe)))

        def ingest_append_probe():
            ingest = adbc_driver_manager.AdbcStatement(connection)
            ingest.set_options(**{"adbc.ingest.target_table": "probe_ing", "adbc.ingest.mode": "adbc.ingest.mode.append"})
            ingest.bind(pa.record_batch([pa.array([4, 5], type=pa.int64())], names=["n"]))
            assert ingest.execute_update() == 2
            ingest.set_sql_query("SELECT n FROM probe_ing ORDER BY n")
            assert read_table(ingest.execute_query()[0]).column("n").to_pylist() == [1, 2, 3, 4, 5]
            ingest.close()
            return "append mode: 5 rows total"

        results.append(("statement", "Ingest: append mode", *probe(ingest_append_probe)))

        def ingest_stream_probe():
            ingest = adbc_driver_manager.AdbcStatement(connection)
            ingest.set_options(**{"adbc.ingest.target_table": "probe_ing_stream"})
            reader = pa.RecordBatchReader.from_batches(
                pa.schema([pa.field("n", pa.int64())]),
                [pa.record_batch([pa.array([7], type=pa.int64())], names=["n"]),
                 pa.record_batch([pa.array([8, 9], type=pa.int64())], names=["n"])],
            )
            ingest.bind_stream(reader)
            assert ingest.execute_update() == 3
            ingest.set_sql_query("SELECT n FROM probe_ing_stream ORDER BY n")
            assert read_table(ingest.execute_query()[0]).column("n").to_pylist() == [7, 8, 9]
            ingest.close()
            # a stream with no batches still creates the table with its schema
            empty = adbc_driver_manager.AdbcStatement(connection)
            empty.set_options(**{"adbc.ingest.target_table": "probe_empty"})
            empty.bind_stream(pa.RecordBatchReader.from_batches(pa.schema([pa.field("e", pa.int32())]), []))
            assert empty.execute_update() == 0
            empty.set_sql_query("SELECT count(*) AS n FROM probe_empty")
            assert read_table(empty.execute_query()[0]).to_pylist() == [{"n": 0}]
            empty.close()
            return "stream of 2 batches ingests 3 rows; empty stream creates an empty table"

        results.append(("statement", "Ingest: BindStream + ExecuteUpdate", *probe(ingest_stream_probe)))

        def insert_stream_probe():
            ins = adbc_driver_manager.AdbcStatement(connection)
            ins.set_sql_query("INSERT INTO probe_ing VALUES ($1)")
            reader = pa.RecordBatchReader.from_batches(
                pa.schema([pa.field("n", pa.int64())]),
                [pa.record_batch([pa.array([50, 60], type=pa.int64())], names=["n"])],
            )
            ins.bind_stream(reader)
            assert ins.execute_update() == 2
            ins.set_sql_query("SELECT n FROM probe_ing ORDER BY n")
            assert read_table(ins.execute_query()[0]).column("n").to_pylist() == [1, 2, 3, 4, 5, 50, 60]
            ins.close()
            return "INSERT ... VALUES ($1) with a bound stream appends all its rows"

        results.append(("statement", "ExecuteUpdate (INSERT with BindStream)", *probe(insert_stream_probe)))

        results.append(("statement", "ExecutePartitions", *probe(statement.execute_partitions)))
        results.append(("statement", "SetSubstraitPlan", *probe(statement.set_substrait_plan, b"\x00")))
        results.append(("statement", "SetOption(unknown) -> NOT_FOUND", *probe(statement.set_options, expect_not_found=True, **{"adbc.fake.option": "1"})))
        results.append(("statement", "Cancel", *probe(statement.cancel)))

        # Error reporting and type round trips go through the DB-API cursor (it exposes SQLSTATE)
        import adbc_driver_manager.dbapi

        with adbc_driver_manager.dbapi.connect(driver=str(DRIVER.resolve()), db_kwargs={"uri": tmp}) as dbapi_conn:
            with dbapi_conn.cursor() as cursor:
                try:
                    cursor.execute("SELECT * FROM missing_table_xyz")
                    results.append(("errors", "failed query raises", False, "no exception"))
                except Exception as error:
                    results.append(("errors", "failed query raises", True,
                                    f"{type(error).__name__}, sqlstate={getattr(error, 'sqlstate', None)!r}, msg={str(error)[:80]!r}"))
                for name, ok, detail in probe_types(cursor):
                    results.append(("types", name, ok, detail))

        statement.close()
        connection.close()
        database.close()

    print(f"\nADBC validation-suite probe of {DRIVER} (adbc_driver_manager {adbc_driver_manager.__version__})\n")
    print("| Area | Feature | Supported | Detail |")
    print("|---|---|---|---|")
    for area, feature, ok, detail in results:
        print(f"| {area} | {feature} | {'yes' if ok else 'NO'} | {detail} |")

    failed = [r for r in results if not r[2]]
    print(f"\n{len(results) - len(failed)}/{len(results)} probes supported; {len(failed)} gaps.")


if __name__ == "__main__":
    main()
