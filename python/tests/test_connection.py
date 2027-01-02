import shutil
import threading
import time

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import plasma as pm


@pytest.fixture
def con(tmp_path):
    with pm.connect(tmp_path / "data") as con:
        yield con


def rows(result):
    return result.to_arrow().to_pydict()


def test_later_statements_see_earlier_ones(con, tmp_path):
    made = con.sql("CREATE TABLE t AS SELECT 1 AS x UNION ALL SELECT 2").to_arrow()
    assert made.column_names == ["result", "rows"]
    assert made.column("rows").to_pylist() == [2]
    assert rows(con.sql("INSERT INTO t VALUES (3)"))["rows"] == [1]
    assert rows(con.sql("CREATE VIEW v AS SELECT x FROM t WHERE x > 1")) == {"result": ["created view v"], "rows": [None]}
    assert rows(con.sql("SELECT sum(x) AS s FROM v")) == {"s": [5]}
    out = tmp_path / "out.csv"
    assert rows(con.sql(f"COPY (SELECT x FROM v) TO '{out}'"))["rows"] == [2]
    assert rows(con.sql(f"COPY t FROM '{out}'"))["rows"] == [2]
    assert rows(con.sql("SELECT count(*) AS n FROM t")) == {"n": [5]}
    assert "Scan" in rows(con.sql("EXPLAIN SELECT x FROM v"))["result"][0]
    assert "rows" in rows(con.sql("EXPLAIN ANALYZE SELECT x FROM v"))["result"][0]


def test_tables_views_and_schemas_stay_after_closing(tmp_path):
    with pm.connect(tmp_path) as con:
        con.sql("CREATE SCHEMA sales")
        con.sql("CREATE TABLE t AS SELECT 1 AS x")
        con.sql("CREATE TABLE sales.t AS SELECT 2 AS x")
        con.sql("CREATE VIEW sales.v AS SELECT x * 10 AS x FROM sales.t")
        assert rows(con.sql("ALTER TABLE t RENAME TO u"))["result"] == ["renamed table t to u"]
    with pm.connect(tmp_path) as con:
        assert rows(con.sql("SELECT u.x, v.x AS y FROM u, sales.v")) == {"x": [1], "y": [20]}
        assert rows(con.sql("DROP SCHEMA sales CASCADE"))["result"] == ["dropped schemas sales, tables sales.t, views sales.v"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["u.parquet"]


def test_a_view_has_the_time_of_the_statement_that_reads_it(con):
    con.sql("CREATE VIEW clock AS SELECT now() AS t")
    first = rows(con.sql("SELECT t FROM clock"))["t"]
    time.sleep(0.01)
    assert rows(con.sql("SELECT t FROM clock"))["t"] > first


@pytest.mark.parametrize("unit", ["s", "ms", "us", "ns"])
@pytest.mark.parametrize("zone", [None, "UTC", "Asia/Tokyo"])
def test_a_time_has_the_same_type_before_and_after_reopening(tmp_path, unit, zone):
    times = pa.table({"t": pa.array([0, 1_700_000_000, None], pa.int64()).cast(pa.timestamp("s")).cast(pa.timestamp(unit, zone))})
    with pm.connect(tmp_path) as con:
        con.sql("CREATE TABLE t AS SELECT t FROM times", times=times)
        con.sql("CREATE VIEW v AS SELECT t FROM t")
        con.sql("CREATE OR REPLACE TABLE t AS SELECT t FROM times", times=times)
        before = con.sql("SELECT t FROM t").to_arrow()
    with pm.connect(tmp_path) as con:
        after = con.sql("SELECT t FROM v").to_arrow()
    assert before.schema == after.schema
    assert before == after
    assert after.column("t").cast(times.schema.field("t").type).to_pylist() == times.column("t").to_pylist()


def test_a_given_table_with_a_dot_in_its_name_is_not_a_table_of_a_schema(tmp_path):
    with pm.connect(tmp_path) as con:
        con.sql("CREATE SCHEMA sales")
        con.sql("CREATE TABLE sales.report AS SELECT 1 AS x")
        given = {"sales.report": pa.table({"x": [2]})}
        both = con.sql('SELECT a.x AS a, b.x AS b FROM sales.report AS a, "sales.report" AS b', **given)
        assert both.to_arrow().to_pylist() == [{"a": 1, "b": 2}]
        with pytest.raises(pm.SqlError, match="only there for this statement"):
            con.sql('DROP TABLE "sales.report"', **given)
        assert con.sql("SELECT x FROM sales.report").to_arrow().to_pylist() == [{"x": 1}]


def test_information_schema_names_types_as_cast_does(tmp_path):
    types = {
        "boolean": (None, None, None, None),
        "tinyint": (8, 2, 0, None),
        "smallint": (16, 2, 0, None),
        "integer": (32, 2, 0, None),
        "bigint": (64, 2, 0, None),
        "utinyint": (8, 2, 0, None),
        "usmallint": (16, 2, 0, None),
        "uinteger": (32, 2, 0, None),
        "ubigint": (64, 2, 0, None),
        "real": (24, 2, None, None),
        "double precision": (53, 2, None, None),
        "decimal(38, 9)": (38, 10, 9, None),
        "text": (None, None, None, None),
        "bytea": (None, None, None, None),
        "date": (None, None, None, 0),
        "time(6)": (None, None, None, 6),
        "timestamp(3)": (None, None, None, 3),
        "timestamp(9)": (None, None, None, 9),
        "timestamp(6) with time zone": (None, None, None, 6),
        "interval day to second(6)": (None, None, None, 6),
    }
    with pm.connect(tmp_path) as con:
        con.sql("CREATE VIEW v AS SELECT " + ", ".join(f"CAST(NULL AS {t}) AS c{i}" for i, t in enumerate(types)))
        rows = con.sql(
            "SELECT data_type, numeric_precision, numeric_precision_radix, numeric_scale, datetime_precision "
            "FROM information_schema.columns ORDER BY ordinal_position"
        ).to_arrow()
    assert [tuple(r.values()) for r in rows.to_pylist()] == [(t, *sizes) for t, sizes in types.items()]


def test_information_schema_lists_neither_given_tables_nor_columns_of_a_broken_view(tmp_path):
    with pm.connect(tmp_path) as con:
        con.sql("CREATE TABLE t AS SELECT 1 AS x")
        con.sql("CREATE VIEW v AS SELECT x FROM t")
        given = con.sql("SELECT table_name FROM information_schema.tables, extra", extra=pa.table({"y": [1]}))
        assert sorted(given.to_arrow()["table_name"].to_pylist()) == ["t", "v"]
    (tmp_path / "t.parquet").unlink()
    with pm.connect(tmp_path) as con:
        assert con.sql("SELECT table_name FROM information_schema.tables").to_arrow().to_pylist() == [{"table_name": "v"}]
        assert con.sql("SELECT column_name FROM information_schema.columns").to_arrow().to_pylist() == []


def test_a_closed_connection_says_so_and_keeps_its_results(tmp_path):
    con = pm.connect(tmp_path)
    result = con.sql("SELECT 1 AS x")
    con.close()
    con.close()
    with pytest.raises(pm.SqlError, match="the connection is closed; open it again with pm.connect"):
        con.sql("SELECT 1")
    assert rows(result) == {"x": [1]}


def test_arguments_are_tables_for_one_statement(con, tmp_path):
    pq.write_table(pa.table({"x": [7]}), tmp_path / "file.parquet")
    tables = {
        "arrow": pa.table({"x": [1, 2]}),
        "frame": pd.DataFrame({"x": [3]}),
        "earlier": con.sql("SELECT 4 AS x"),
        "file": tmp_path / "file.parquet",
    }
    for name, value in tables.items():
        con.sql(f"CREATE TABLE kept_{name} AS SELECT x FROM {name}", **{name: value})
        with pytest.raises(pm.SqlError, match=f"table {name} does not exist.*pass it as a keyword argument"):
            con.sql(f"SELECT x FROM {name}")
    total = con.sql(" UNION ALL ".join(f"SELECT x FROM kept_{n}" for n in tables))
    assert sorted(rows(total)["x"]) == [1, 2, 3, 4, 7]


def test_a_delta_table_is_refused_with_another_way(con, tmp_path):
    (tmp_path / "d" / "_delta_log").mkdir(parents=True)
    for value in (pm.DeltaTable(tmp_path / "d"), str(tmp_path / "d")):
        with pytest.raises(TypeError, match="`d` is a Delta table"):
            con.sql("SELECT * FROM d", d=value)


@pytest.mark.parametrize(
    "change",
    ["CREATE OR REPLACE TABLE t AS SELECT 0 AS n", "DROP TABLE t", "INSERT INTO t SELECT n FROM t", "  /* c */ DROP TABLE t"],
)
def test_a_half_read_result_keeps_its_rows_when_the_table_changes(tmp_path, change):
    count = 300_000
    pq.write_table(pa.table({"n": range(count)}), tmp_path / "t.parquet", row_group_size=1000)
    with pm.connect(tmp_path) as con:
        result = con.sql("SELECT n FROM t")
        reader = result.to_reader()
        first = reader.read_next_batch()
        con.sql(change)
        rest = reader.read_all()
    assert first.num_rows + rest.num_rows == count
    assert rest.column("n")[-1].as_py() == count - 1


def test_a_failing_result_does_not_stop_the_next_statement(tmp_path):
    pq.write_table(pa.table({"n": range(300_000)}), tmp_path / "t.parquet", row_group_size=1000)
    with pm.connect(tmp_path) as con:
        result = con.sql("SELECT 10 / (n - 299999) AS x FROM t")
        con.sql("DROP TABLE t")
        with pytest.raises(pm.SqlError, match="division by zero"):
            result.to_arrow()


def test_two_connections_do_not_share_tables(tmp_path):
    with pm.connect(tmp_path / "a") as a, pm.connect(tmp_path / "b") as b:
        a.sql("CREATE TABLE t AS SELECT 'a' AS who")
        b.sql("CREATE TABLE t AS SELECT 'b' AS who")
        assert rows(a.sql("SELECT who FROM t")) == {"who": ["a"]}
        assert rows(b.sql("SELECT who FROM t")) == {"who": ["b"]}


def test_threads_share_a_connection(con):
    con.sql("CREATE TABLE t AS SELECT 0 AS n")
    failed = []

    def work(i):
        try:
            for k in range(5):
                con.sql(f"INSERT INTO t VALUES ({i * 5 + k + 1})")
                assert con.sql("SELECT n FROM t").to_arrow().num_rows >= k + 2
        except BaseException as e:
            failed.append(e)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert failed == []
    assert rows(con.sql("SELECT count(*) AS n, sum(n) AS s FROM t")) == {"n": [41], "s": [820]}


def test_a_result_can_be_read_while_another_thread_runs_statements(con):
    failed = []

    def work(query):
        try:
            for _ in range(600):
                assert con.sql(query).to_arrow().num_rows == 1
        except BaseException as e:
            failed.append(e)

    queries = ["SELECT 1 AS n"] * 6 + ["CREATE OR REPLACE VIEW v AS SELECT 1 AS n"] * 3
    threads = [threading.Thread(target=work, args=(q,)) for q in queries]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert failed == []


def test_an_error_in_a_statement_keeps_the_connection_usable(con):
    con.sql("CREATE TABLE t AS SELECT 1 AS x")
    with pytest.raises(pm.SqlError, match="already exists"):
        con.sql("CREATE TABLE t AS SELECT 2 AS x")
    with pytest.raises(pm.SqlError, match="syntax error"):
        con.sql("SELEC 1")
    assert rows(con.sql("SELECT x FROM t")) == {"x": [1]}


@pytest.fixture
def large(tmp_path):
    """A Parquet file of 800,000 rows and about 50 MB in memory, in small row groups."""
    path = tmp_path / "large.parquet"
    ids = pa.array(range(800_000))
    table = pa.table({"id": ids, "text": pa.array([f"a text that is not stored inline {i}" for i in range(800_000)])})
    pq.write_table(table, path, row_group_size=50_000)
    return str(path)


def test_statements_write_results_larger_than_the_memory_limit(tmp_path, large):
    data = tmp_path / "data"
    data.mkdir()
    for name in ("a", "b", "c"):
        shutil.copy(large, data / f"{name}.parquet")
    with pm.connect(data, memory_limit=24 << 20) as con:
        assert rows(con.sql(f"COPY a TO '{tmp_path / 'out.parquet'}'"))["rows"] == [800_000]
        assert rows(con.sql(f"COPY a TO '{tmp_path / 'out.csv'}'"))["rows"] == [800_000]
        assert rows(con.sql("CREATE TABLE made AS SELECT * FROM a"))["rows"] == [800_000]
        assert rows(con.sql("INSERT INTO b SELECT -id - 1, text FROM a"))["rows"] == [800_000]
        assert rows(con.sql(f"COPY c FROM '{tmp_path / 'out.csv'}'"))["rows"] == [800_000]
    source = pq.read_table(large).column("id").to_pylist()
    assert pq.read_table(tmp_path / "out.parquet").column("id").to_pylist() == source
    assert pq.read_table(data / "made.parquet").column("id").to_pylist() == source
    assert pq.read_table(data / "b.parquet").column("id").to_pylist() == source + [-i - 1 for i in source]
    assert pq.read_table(data / "c.parquet").column("id").to_pylist() == source + source


@pytest.mark.parametrize("statement", ["CREATE OR REPLACE TABLE t AS", "INSERT INTO t", "COPY"])
def test_a_statement_that_fails_halfway_keeps_the_old_rows_and_leaves_no_file(tmp_path, large, statement):
    data = tmp_path / "data"
    with pm.connect(data) as con:
        con.sql("CREATE TABLE t AS SELECT 1 AS x")
        query = "SELECT 1 / (id - 790000) AS x FROM l"
        full = f"COPY ({query}) TO '{data / 'out.parquet'}'" if statement == "COPY" else f"{statement} {query}"
        with pytest.raises(pm.SqlError, match="division by zero"):
            con.sql(full, l=large)
        assert rows(con.sql("SELECT x FROM t")) == {"x": [1]}
    assert [p.name for p in data.iterdir()] == ["t.parquet"]


def test_a_statement_writes_rows_of_information_schema(con):
    con.sql("CREATE TABLE names AS SELECT table_name FROM information_schema.tables WHERE table_schema = 'information_schema'")
    con.sql("INSERT INTO names SELECT schema_name FROM information_schema.schemata")
    assert rows(con.sql("SELECT table_name FROM names"))["table_name"] == ["public"]
