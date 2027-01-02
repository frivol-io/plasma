"""Tests for the ADBC driver (pkg/bindings/adbc) through adbc_driver_manager.

The driver library is built with `blood build plasma.adbc` (the `adbc` pre-push hook does it); these
tests skip when neither the built library, Blood, nor adbc_driver_manager is available. Run them
with the driver manager installed:

    uv run --no-sync --with adbc-driver-manager pytest python/tests/test_adbc.py
"""

import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
SUFFIX = "dylib" if sys.platform == "darwin" else "so"
DRIVER = ROOT / "build" / f"libplasma_adbc.{SUFFIX}"

adbc_driver_manager = pytest.importorskip("adbc_driver_manager", reason="needs adbc-driver-manager (uv run --with adbc-driver-manager)")
pa = pytest.importorskip("pyarrow")


@pytest.fixture(scope="module")
def driver_path() -> pathlib.Path:
    if not DRIVER.exists():
        blood = shutil.which("blood")
        if blood is None:
            pytest.skip("the driver library is not built and Blood is not on PATH")
        DRIVER.parent.mkdir(exist_ok=True)
        subprocess.run(
            [blood, "build", "plasma.adbc", "--emit", "cdylib", "-o", str(DRIVER)],
            cwd=ROOT,
            check=True,
        )
    return DRIVER.resolve()


@pytest.fixture()
def connection(driver_path, tmp_path):
    pq = pytest.importorskip("pyarrow.parquet")
    pq.write_table(pa.table({"id": [1, 2, 3], "tag": ["x", "y", "z"]}), tmp_path / "items.parquet")
    database = adbc_driver_manager.AdbcDatabase(driver=str(driver_path), uri=str(tmp_path))
    conn = adbc_driver_manager.AdbcConnection(database)
    yield conn
    conn.close()
    database.close()


def read(handle):
    return pa.RecordBatchReader._import_from_c(handle.address).read_all()


def test_get_info(connection):
    table = read(connection.get_info())
    values = {int(row["info_name"]): row["info_value"] for row in table.to_pylist()}
    assert values[adbc_driver_manager.AdbcInfoCode.VENDOR_NAME] == "Plasma" or values.get(0) == "Plasma"
    assert values[100] == "plasma"  # ADBC_INFO_DRIVER_NAME
    assert values[101] == "0.0.0"  # ADBC_INFO_DRIVER_VERSION
    assert values[103] == "1.1.0"  # ADBC_INFO_DRIVER_ADBC_VERSION
    assert values[3] is True  # ADBC_INFO_VENDOR_SQL
    assert values[4] is False  # ADBC_INFO_VENDOR_SUBSTRAIT
    # the info_value column is the dense union of the ADBC INFO_SCHEMA
    assert "dense_union" in str(table.schema.field("info_value").type)


def test_get_info_codes(connection):
    table = read(connection.get_info([100, 101]))
    assert sorted(int(row["info_name"]) for row in table.to_pylist()) == [100, 101]


def test_get_objects_lists_the_uri_tables(connection):
    rows = read(connection.get_objects(depth=adbc_driver_manager.GetObjectsDepth.ALL)).to_pylist()
    assert [obj["catalog_name"] for obj in rows] == ["plasma"]
    tables = [
        (schema["db_schema_name"], t["table_name"], t["table_type"])
        for obj in rows
        for schema in obj["catalog_db_schemas"]
        for t in schema["db_schema_tables"]
    ]
    assert tables == [("public", "items", "table")]
    columns = [
        (c["column_name"], c["ordinal_position"], c["xdbc_type_name"], c["xdbc_is_nullable"])
        for obj in rows
        for schema in obj["catalog_db_schemas"]
        for t in schema["db_schema_tables"]
        for c in t["table_columns"]
    ]
    assert columns == [("id", 1, "bigint", "YES"), ("tag", 2, "text", "YES")]


def test_get_objects_depth_and_filters(connection):
    catalogs = read(connection.get_objects(depth=adbc_driver_manager.GetObjectsDepth.CATALOGS)).to_pylist()
    assert catalogs[0]["catalog_db_schemas"] is None
    tables = read(connection.get_objects(depth=adbc_driver_manager.GetObjectsDepth.TABLES)).to_pylist()
    listed = [t for obj in tables for s in obj["catalog_db_schemas"] for t in s["db_schema_tables"]]
    assert [t["table_name"] for t in listed] == ["items"]
    assert all(t["table_columns"] is None for t in listed)
    filtered = read(connection.get_objects(
        depth=adbc_driver_manager.GetObjectsDepth.TABLES, table_name="ite%")).to_pylist()
    names = [t["table_name"] for obj in filtered for s in obj["catalog_db_schemas"] for t in s["db_schema_tables"]]
    assert names == ["items"]
    none = read(connection.get_objects(depth=adbc_driver_manager.GetObjectsDepth.TABLES, catalog="nope")).to_pylist()
    assert none == []


def test_get_table_schema(connection):
    handle = connection.get_table_schema(None, None, "items")
    schema = pa.Schema._import_from_c(handle.address)
    assert schema.names == ["id", "tag"]
    assert str(schema.field("id").type) == "int64"
    assert str(schema.field("tag").type) in ("string", "string_view")


def test_get_table_schema_missing_is_not_found(connection):
    with pytest.raises(Exception) as excinfo:
        connection.get_table_schema(None, None, "no_such_table_xyz")
    assert "NOT_FOUND" in str(excinfo.value)


def test_get_table_types(connection):
    table = read(connection.get_table_types())
    values = [row["table_type"] if isinstance(row, dict) else row for row in table.to_pylist()]
    assert values == ["table", "view"]
    assert table.schema.names == ["table_type"]


def test_query_reads_the_metadata_tables(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    statement.set_sql_query("SELECT count(*) AS n, max(tag) AS last FROM items")
    handle, _ = statement.execute_query()
    table = read(handle)
    assert table.to_pylist() == [{"n": 3, "last": "z"}]
    statement.close()


def test_bind_parameterized_query(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    # $n placeholders: a 3-row bound batch makes the query answer one row per bound row
    statement.set_sql_query("SELECT $1 AS a, $2 AS b ORDER BY a")
    statement.bind(pa.record_batch(
        [pa.array([10, 20, 30], type=pa.int64()), pa.array(["x", "y", "z"])], names=["a", "b"]))
    handle, _ = statement.execute_query()
    assert read(handle).to_pylist() == [{"a": 10, "b": "x"}, {"a": 20, "b": "y"}, {"a": 30, "b": "z"}]
    # ? placeholders, against a table of the uri directory
    statement.set_sql_query("SELECT tag FROM items WHERE id = ?")
    statement.bind(pa.record_batch([pa.array([2], type=pa.int64())], names=["id"]))
    handle, _ = statement.execute_query()
    assert read(handle).to_pylist() == [{"tag": "y"}]
    # a null parameter stays a typed null
    statement.set_sql_query("SELECT $1 + 1 AS v")
    statement.bind(pa.record_batch([pa.array([None], type=pa.int64())], names=["v"]))
    handle, _ = statement.execute_query()
    assert read(handle).to_pylist() == [{"v": None}]
    statement.close()


def test_bind_param_count_mismatch_fails(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    statement.set_sql_query("SELECT $1, $2")
    statement.bind(pa.record_batch([pa.array([1], type=pa.int64())], names=["a"]))
    with pytest.raises(Exception, match="parameter \\$2"):
        statement.execute_query()
    statement.close()


def test_bind_stream_query(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    statement.set_sql_query("SELECT $1 AS a ORDER BY a")
    reader = pa.RecordBatchReader.from_batches(
        pa.schema([pa.field("a", pa.int64())]),
        [pa.record_batch([pa.array([5, 6, 7], type=pa.int64())], names=["a"])],
    )
    statement.bind_stream(reader)
    handle, _ = statement.execute_query()
    assert read(handle).column("a").to_pylist() == [5, 6, 7]
    statement.close()


def test_get_parameter_schema(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    statement.set_sql_query("SELECT $1, $2, ?")
    handle = statement.get_parameter_schema()
    schema = pa.Schema._import_from_c(handle.address)
    assert schema.names == ["param1", "param2"]
    assert all(str(field.type) == "string" and field.nullable for field in schema)
    statement.close()


def test_execute_update_runs_ddl_and_dml(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    statement.set_sql_query("CREATE TABLE report AS SELECT id * 10 AS ten FROM items ORDER BY id")
    assert statement.execute_update() == 3
    statement.set_sql_query("INSERT INTO report VALUES (100)")
    assert statement.execute_update() == 1
    statement.set_sql_query("SELECT ten FROM report ORDER BY ten")
    handle, _ = statement.execute_query()
    assert read(handle).column("ten").to_pylist() == [10, 20, 30, 100]
    statement.close()


def test_ingest_bind_create_and_append(connection):
    ingest = adbc_driver_manager.AdbcStatement(connection)
    ingest.set_options(**{"adbc.ingest.target_table": "ing"})
    ingest.bind(pa.record_batch([pa.array([1, 2, 3], type=pa.int64())], names=["n"]))
    assert ingest.execute_update() == 3
    ingest.close()

    # create again fails with ALREADY_EXISTS
    again = adbc_driver_manager.AdbcStatement(connection)
    again.set_options(**{"adbc.ingest.target_table": "ing"})
    again.bind(pa.record_batch([pa.array([9], type=pa.int64())], names=["n"]))
    with pytest.raises(Exception, match="ALREADY_EXISTS"):
        again.execute_update()
    again.close()

    # append adds rows
    append = adbc_driver_manager.AdbcStatement(connection)
    append.set_options(**{"adbc.ingest.target_table": "ing", "adbc.ingest.mode": "adbc.ingest.mode.append"})
    append.bind(pa.record_batch([pa.array([4, 5], type=pa.int64())], names=["n"]))
    assert append.execute_update() == 2
    append.close()

    # append to a missing table fails with NOT_FOUND
    missing = adbc_driver_manager.AdbcStatement(connection)
    missing.set_options(**{"adbc.ingest.target_table": "no_such_ing", "adbc.ingest.mode": "adbc.ingest.mode.append"})
    missing.bind(pa.record_batch([pa.array([1], type=pa.int64())], names=["n"]))
    with pytest.raises(Exception, match="NOT_FOUND"):
        missing.execute_update()
    missing.close()

    check = adbc_driver_manager.AdbcStatement(connection)
    check.set_sql_query("SELECT n FROM ing ORDER BY n")
    handle, _ = check.execute_query()
    assert read(handle).column("n").to_pylist() == [1, 2, 3, 4, 5]
    check.close()


def test_ingest_replaces_the_query_of_a_statement(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    statement.set_sql_query("DROP TABLE IF EXISTS after_query")
    statement.execute_update()
    statement.set_options(**{"adbc.ingest.target_table": "after_query"})
    statement.bind(pa.record_batch([pa.array([1, 2, 3], type=pa.int64())], names=["n"]))
    assert statement.execute_update() == 3
    statement.set_sql_query("SELECT count(*) AS n FROM after_query")
    handle, _ = statement.execute_query()
    assert read(handle).to_pydict() == {"n": [3]}
    statement.close()


def test_drop_and_replace_a_table(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    for sql, rows in [
        ("CREATE TABLE gone AS SELECT 1 AS n", 1),
        ("CREATE OR REPLACE TABLE gone AS SELECT 1 AS n UNION ALL SELECT n + 1 FROM gone", 2),
        ("DROP TABLE gone", 0),
    ]:
        statement.set_sql_query(sql)
        assert statement.execute_update() == rows
    statement.set_sql_query("DROP TABLE gone")
    with pytest.raises(Exception, match="NOT_FOUND"):
        statement.execute_update()
    statement.close()


def test_queries_see_schemas_and_views(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    for sql in [
        "CREATE SCHEMA sales",
        "CREATE TABLE sales.items AS SELECT 10 AS n",
        "CREATE VIEW sales.v AS SELECT id + n AS id FROM items, sales.items AS s",
    ]:
        statement.set_sql_query(sql)
        statement.execute_update()
    statement.set_sql_query("SELECT v.id, s.n FROM sales.v, sales.items AS s ORDER BY id")
    handle, _ = statement.execute_query()
    assert read(handle).to_pydict() == {"id": [11, 12, 13], "n": [10, 10, 10]}
    statement.close()
    objects = read(connection.get_objects(depth=adbc_driver_manager.GetObjectsDepth.TABLES)).to_pylist()
    assert [(s["db_schema_name"], [t["table_name"] for t in s["db_schema_tables"]]) for s in objects[0]["catalog_db_schemas"]] == [
        ("public", ["items"]),
        ("sales", ["items", "v"]),
    ]


def test_ingest_bind_stream(connection):
    ingest = adbc_driver_manager.AdbcStatement(connection)
    ingest.set_options(**{"adbc.ingest.target_table": "ing_stream"})
    reader = pa.RecordBatchReader.from_batches(
        pa.schema([pa.field("n", pa.int64())]),
        [pa.record_batch([pa.array([7], type=pa.int64())], names=["n"]),
         pa.record_batch([pa.array([8, 9], type=pa.int64())], names=["n"])],
    )
    ingest.bind_stream(reader)
    assert ingest.execute_update() == 3
    ingest.set_sql_query("SELECT n FROM ing_stream ORDER BY n")
    handle, _ = ingest.execute_query()
    assert read(handle).column("n").to_pylist() == [7, 8, 9]
    ingest.close()


def test_ingest_empty_stream_creates_empty_table(connection):
    ingest = adbc_driver_manager.AdbcStatement(connection)
    ingest.set_options(**{"adbc.ingest.target_table": "ing_empty"})
    ingest.bind_stream(pa.RecordBatchReader.from_batches(pa.schema([pa.field("e", pa.int32())]), []))
    assert ingest.execute_update() == 0
    ingest.set_sql_query("SELECT count(*) AS n FROM ing_empty")
    handle, _ = ingest.execute_query()
    assert read(handle).to_pylist() == [{"n": 0}]
    ingest.close()


def test_insert_with_bound_stream_appends_all_rows(connection):
    ins = adbc_driver_manager.AdbcStatement(connection)
    ins.set_sql_query("INSERT INTO items VALUES ($1, $2)")
    reader = pa.RecordBatchReader.from_batches(
        pa.schema([pa.field("id", pa.int64()), pa.field("tag", pa.string())]),
        [pa.record_batch([pa.array([9, 10], type=pa.int64()), pa.array(["p", "q"])], names=["id", "tag"])],
    )
    ins.bind_stream(reader)
    assert ins.execute_update() == 2
    ins.set_sql_query("SELECT id, tag FROM items ORDER BY id")
    handle, _ = ins.execute_query()
    assert read(handle).to_pylist() == [
        {"id": 1, "tag": "x"}, {"id": 2, "tag": "y"}, {"id": 3, "tag": "z"},
        {"id": 9, "tag": "p"}, {"id": 10, "tag": "q"},
    ]
    ins.close()


def test_get_statistics_derives_row_and_column_stats(connection):
    handle = connection.get_statistics()
    table = read(handle)
    assert table.schema.names == ["catalog_name", "catalog_db_schemas"]
    rows = [
        (s["db_schema_name"], stat["table_name"], stat["column_name"], int(stat["statistic_key"]),
         stat["statistic_value"], stat["statistic_is_approximate"])
        for obj in table.to_pylist() for s in obj["catalog_db_schemas"] for stat in s["db_schema_statistics"]
    ]
    # items has 3 rows, read exactly from the Parquet footer
    assert ("public", "items", None, 6, 3, False) in rows
    # per-column null counts and exact min/max from the footer
    assert ("public", "items", "id", 5, 0, False) in rows
    assert ("public", "items", "id", 4, 1, False) in rows
    assert ("public", "items", "id", 3, 3, False) in rows
    assert ("public", "items", "tag", 3, b"z", False) in rows
    assert all(r[5] is False for r in rows)


def test_get_statistics_patterns_and_empty_with_schema(connection):
    handle = connection.get_statistics(table_name="ite%")
    assert read(handle).num_rows == 1
    empty = read(connection.get_statistics(table_name="no_such_%"))
    assert empty.num_rows == 0
    assert empty.schema.names == ["catalog_name", "catalog_db_schemas"]
    assert empty.schema.field("catalog_db_schemas").type.value_type.num_fields == 2
    none = read(connection.get_statistics(catalog="no_such_catalog"))
    assert none.num_rows == 0 and none.schema.names == ["catalog_name", "catalog_db_schemas"]


def test_get_statistic_names(connection):
    handle = connection.get_statistic_names()
    table = read(handle)
    assert table.schema.names == ["statistic_name", "statistic_key"]
    rows = {row["statistic_name"]: int(row["statistic_key"]) for row in table.to_pylist()}
    assert rows["adbc.statistic.row_count"] == 6
    assert rows["adbc.statistic.null_count"] == 5
    assert rows["adbc.statistic.distinct_count"] == 1
    assert rows["adbc.statistic.min_value"] == 4
    assert rows["adbc.statistic.max_value"] == 3


def test_read_partition_is_not_implemented_cleanly(connection):
    with pytest.raises(Exception, match="NOT_IMPLEMENTED"):
        connection.read_partition(b"\x00")


def test_execute_partitions_and_substrait_are_not_implemented_cleanly(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    statement.set_sql_query("SELECT 1")
    with pytest.raises(Exception, match="NOT_IMPLEMENTED"):
        statement.execute_partitions()
    with pytest.raises(Exception, match="NOT_IMPLEMENTED"):
        statement.set_substrait_plan(b"\x00")
    statement.close()


def test_cancel_connection_and_statement(connection):
    # cancelling an idle session is a no-op, and statements still run afterwards
    connection.cancel()
    statement = adbc_driver_manager.AdbcStatement(connection)
    statement.cancel()
    statement.set_sql_query("SELECT count(*) AS n FROM items")
    handle, _ = statement.execute_query()
    assert read(handle).to_pylist() == [{"n": 3}]
    statement.close()


def test_database_options_round_trip(driver_path, tmp_path):
    database = adbc_driver_manager.AdbcDatabase(driver=str(driver_path), uri=str(tmp_path), username="u", password="p")
    assert database.get_option("uri") == str(tmp_path)
    assert database.get_option("username") == "u"
    assert database.get_option_bytes("password") == b"p"
    with pytest.raises(Exception, match="NOT_FOUND"):
        database.get_option("adbc.fake.option")
    with pytest.raises(Exception, match="NOT_FOUND"):
        database.set_options(**{"adbc.fake.option": "1"})
    # a typed getter on a string option is a clean INVALID_ARGUMENT
    with pytest.raises(Exception, match="INVALID_ARGUMENT"):
        database.get_option_int("username")
    database.close()


def test_connection_options_round_trip(connection):
    # the defaults answer before any SetOption
    assert connection.get_option("adbc.connection.autocommit") == "true"
    assert connection.get_option("adbc.connection.readonly") == "false"
    connection.set_options(**{"adbc.connection.autocommit": "false"})
    assert connection.get_option("adbc.connection.autocommit") == "false"
    with pytest.raises(Exception, match="INVALID_ARGUMENT"):
        connection.set_options(**{"adbc.connection.autocommit": "maybe"})
    with pytest.raises(Exception, match="NOT_FOUND"):
        connection.get_option("adbc.fake.option")
    with pytest.raises(Exception, match="NOT_FOUND"):
        connection.set_options(**{"adbc.fake.option": "1"})


def test_statement_options_round_trip(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    statement.set_options(**{"adbc.ingest.target_table": "opt_t", "adbc.ingest.mode": "adbc.ingest.mode.append"})
    assert statement.get_option("adbc.ingest.target_table") == "opt_t"
    assert statement.get_option_bytes("adbc.ingest.target_table") == b"opt_t"
    assert statement.get_option("adbc.ingest.mode") == "adbc.ingest.mode.append"
    statement.set_options(**{"adbc.ingest.target_table": "opt_t2"})
    assert statement.get_option("adbc.ingest.target_table") == "opt_t2"
    with pytest.raises(Exception, match="NOT_FOUND"):
        statement.get_option("adbc.fake.option")
    with pytest.raises(Exception, match="NOT_FOUND"):
        statement.set_options(**{"adbc.fake.option": "1"})
    with pytest.raises(Exception, match="INVALID_ARGUMENT"):
        statement.set_options(**{"adbc.ingest.mode": "adbc.ingest.mode.bogus"})
    statement.close()


def test_error_sqlstates(connection):
    statement = adbc_driver_manager.AdbcStatement(connection)
    statement.set_sql_query("SELECT * FROM missing_table_xyz")
    with pytest.raises(Exception) as excinfo:
        statement.execute_query()
    assert "NOT_FOUND" in str(excinfo.value)
    assert getattr(excinfo.value, "sqlstate", None) == "42P01"
    statement.set_sql_query("SELECT * FROM")
    with pytest.raises(Exception) as excinfo:
        statement.execute_query()
    assert getattr(excinfo.value, "sqlstate", None) == "42601"
    statement.set_sql_query("SELECT no_such_col_xyz FROM items")
    with pytest.raises(Exception) as excinfo:
        statement.execute_query()
    assert getattr(excinfo.value, "sqlstate", None) == "42703"
    # a create over an existing table: ALREADY_EXISTS with 42P07
    statement.set_sql_query("CREATE TABLE items AS SELECT 1 AS x")
    with pytest.raises(Exception) as excinfo:
        statement.execute_update()
    assert "ALREADY_EXISTS" in str(excinfo.value)
    assert getattr(excinfo.value, "sqlstate", None) == "42P07"
    statement.close()
