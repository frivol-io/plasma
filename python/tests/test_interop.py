import ctypes
import datetime
import decimal

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import plasma as pm

ARRAY_SLOTS = 10
ARRAY_BUFFERS = 5
ARRAY_CHILDREN = 6


def _column_data_address(batch, column: int) -> int:
    """The address of a column's data buffer in an exported ArrowArray record batch."""
    children = ctypes.cast(batch[ARRAY_CHILDREN], ctypes.POINTER(ctypes.c_uint64))
    child = (ctypes.c_uint64 * ARRAY_SLOTS).from_address(children[column])
    buffers = ctypes.cast(child[ARRAY_BUFFERS], ctypes.POINTER(ctypes.c_void_p))
    return buffers[1] or 0


CASES = [
    pa.array([True, None, False], pa.bool_()),
    pa.array([1, None, -3], pa.int8()),
    pa.array([1, None, -3], pa.int16()),
    pa.array([1, None, -3], pa.int32()),
    pa.array([1, None, -(2**63)], pa.int64()),
    pa.array([1, None, 255], pa.uint8()),
    pa.array([1, None, 65535], pa.uint16()),
    pa.array([1, None, 2**32 - 1], pa.uint32()),
    pa.array([1, None, 2**64 - 1], pa.uint64()),
    pa.array([1.5, None, float("inf")], pa.float32()),
    pa.array([1.5, None, -0.0], pa.float64()),
    pa.array(["a", None, "a string longer than twelve"], pa.string()),
    pa.array(["a", None, "é"], pa.large_string()),
    pa.array([b"\x00\x01", None, b""], pa.binary()),
    pa.array([b"x", None, b"y" * 40], pa.large_binary()),
    pa.array(["short", None, "a string longer than twelve"], pa.string_view()),
    pa.array([b"short", None, b"z" * 30], pa.binary_view()),
    pa.array([datetime.date(2024, 2, 29), None], pa.date32()),
    pa.array([datetime.datetime(2024, 3, 1, 12, 34, 56, 500000), None], pa.timestamp("us")),
    pa.array([datetime.datetime(2024, 3, 1), None], pa.timestamp("ns", tz="UTC")),
    pa.array([1, None], pa.duration("ms")),
    pa.array([], pa.int64()),
    pa.array([decimal.Decimal("1.25"), None, decimal.Decimal("-99999999999999999.99")], pa.decimal128(19, 2)),
    pa.array([decimal.Decimal("12345678901234567890123456789012345678"), decimal.Decimal(-1)], pa.decimal128(38, 0)),
]

# Plasma stores strings and binary as views, so those come back as the view type.
VIEW_TYPES = {pa.string(), pa.large_string(), pa.binary(), pa.large_binary()}


def _assert_round_trip(array, out):
    column = out.column("c").combine_chunks()
    assert column.to_pylist() == array.to_pylist()
    if array.type in VIEW_TYPES:
        assert column.type in (pa.string_view(), pa.binary_view())
    else:
        assert column.type == array.type


@pytest.mark.parametrize("array", CASES, ids=lambda a: str(a.type))
def test_arrow_round_trip_through_a_frame(array):
    out = pm.from_arrow(pa.table({"c": array})).collect().to_arrow()
    _assert_round_trip(array, out)


@pytest.mark.parametrize("array", CASES, ids=lambda a: str(a.type))
def test_arrow_round_trip_through_a_lazy_frame_stream(array):
    out = pa.table(pm.from_arrow(pa.table({"c": array})))
    _assert_round_trip(array, out)


def test_sliced_arrays_round_trip():
    array = pa.array([f"value {i}" if i % 3 else None for i in range(100)])
    out = pm.from_arrow(pa.table({"c": array.slice(7, 20)})).collect().to_arrow()
    assert out.column("c").combine_chunks().to_pylist() == array.slice(7, 20).to_pylist()
    numbers = pa.array([i if i % 5 else None for i in range(100)], pa.int32())
    out = pm.from_arrow(pa.table({"c": numbers.slice(13, 50)})).collect().to_arrow()
    assert out.column("c").combine_chunks().equals(numbers.slice(13, 50))


def test_record_batch_round_trip_keeps_field_nullability():
    schema = pa.schema(
        [
            pa.field("id", pa.int64(), nullable=False),
            ("name", pa.string()),
            ("ok", pa.bool_()),
        ]
    )
    batch = pa.record_batch([pa.array([1, 2]), pa.array(["x", None]), pa.array([True, None])], schema=schema)
    out = pm.from_arrow(batch).collect().to_arrow()
    assert out.column("id").combine_chunks().equals(batch.column("id"))
    assert out.column("name").combine_chunks().to_pylist() == ["x", None]
    assert out.schema.field("id").nullable is False
    assert out.schema.field("name").nullable is True


def test_chunked_table_round_trip():
    table = pa.table(
        {
            "a": pa.chunked_array([[1, 2], [3, 4], [5, 6]]),
            "b": pa.chunked_array([["x"], ["y", "z"], ["w", "v", "u"]]),
        }
    )
    out = pm.from_arrow(table).collect().to_arrow()
    assert out.to_pydict() == table.to_pydict()


def test_frame_constructor_takes_arrow_and_pandas():
    assert pm.DataFrame(pa.table({"a": [1, 2]})).to_pylist() == [{"a": 1}, {"a": 2}]
    assert pm.DataFrame(pa.record_batch({"a": [3]})).to_pylist() == [{"a": 3}]
    assert pm.DataFrame(pd.DataFrame({"a": [4, 5]})).to_pylist() == [{"a": 4}, {"a": 5}]
    assert pm.DataFrame(pm.DataFrame({"a": [6]})).to_pylist() == [{"a": 6}]


def test_pandas_round_trip():
    pdf = pd.DataFrame(
        {
            "i": [1, 2, 3],
            "f": [1.5, 2.5, 3.5],
            "b": [True, False, True],
            "s": ["x", "y", "z"],
            "t": pd.to_datetime(["2024-03-01", "2024-03-02", "2024-03-03"]),
        }
    )
    out = pm.from_pandas(pdf).collect().to_pandas()
    pd.testing.assert_frame_equal(out, pdf)


def test_pandas_round_trip_with_nulls():
    pdf = pd.DataFrame({"a": [1, None, 3], "s": ["x", None, "z"]})
    out = pm.from_pandas(pdf).collect().to_pandas()
    assert out["a"].isna().tolist() == [False, True, False]
    assert out["a"].dropna().tolist() == [1.0, 3.0]
    assert out["s"].isna().tolist() == [False, True, False]
    assert out["s"].dropna().tolist() == ["x", "z"]


def test_lazy_frame_to_pandas_and_to_arrow():
    lazy = (
        pm.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
        .lazy()
        .group_by(pm.col("city"))
        .agg(pm.sum(pm.col("qty")).alias("total"))
        .sort(pm.col("city"))
    )
    assert lazy.to_arrow().to_pydict() == {"city": ["Lima", "Oslo"], "total": [5, 5]}
    pd.testing.assert_frame_equal(lazy.to_pandas(), pd.DataFrame({"city": ["Lima", "Oslo"], "total": [5, 5]}))


def test_dataframe_arrow_c_stream_is_a_pycapsule():
    df = pm.DataFrame({"a": [1, 2]})
    stream = df.__arrow_c_stream__()
    get_name = ctypes.pythonapi.PyCapsule_GetName
    get_name.restype = ctypes.c_char_p
    get_name.argtypes = [ctypes.py_object]
    assert get_name(stream) == b"arrow_array_stream"
    del stream


def test_pa_table_reads_a_dataframe_stream():
    df = pm.DataFrame({"a": [1, 2], "b": ["x", "y"]})
    assert pa.table(df).to_pydict() == {"a": [1, 2], "b": ["x", "y"]}


def test_pa_table_reads_a_lazy_frame_stream():
    lazy = pm.DataFrame({"a": [1, 2, 3]}).lazy().filter(pm.col("a") > 1)
    assert pa.table(lazy).to_pydict() == {"a": [2, 3]}
    reader = pa.RecordBatchReader.from_stream(pm.DataFrame({"b": ["z"]})).read_all()
    assert reader.to_pydict() == {"b": ["z"]}


def test_frames_are_tables_in_sql():
    df = pm.DataFrame({"a": [1, 2, 3]})
    assert pm.sql("SELECT sum(a) AS total FROM t", t=df).to_arrow().to_pydict() == {"total": [6]}
    lazy = pm.DataFrame({"a": [1, 2, 3]}).lazy().filter(pm.col("a") > 1)
    assert pm.sql("SELECT sum(a) AS total FROM t", t=lazy).to_arrow().to_pydict() == {"total": [5]}


def test_a_lazy_frame_is_planned_into_the_query_not_collected(monkeypatch):
    lazy = pm.DataFrame({"a": [1, 2, 3]}).lazy().filter(pm.col("a") > 1)

    def collected(self, *args, **kwargs):
        raise AssertionError("the frame was collected before the query")

    monkeypatch.setattr(pm.LazyFrame, "collect", collected)
    monkeypatch.setattr(pm.LazyFrame, "__arrow_c_stream__", collected)
    assert pm.sql("SELECT sum(a) AS total FROM t", t=lazy).to_arrow().to_pydict() == {"total": [5]}
    assert pm.sql("SELECT a FROM t WHERE a < 3 ORDER BY a", t=lazy).to_arrow().to_pydict() == {"a": [2]}


def test_a_lazy_frame_over_a_file_is_planned_into_the_query_not_collected(monkeypatch, tmp_path):
    path = tmp_path / "numbers.parquet"
    pq.write_table(pa.table({"a": [1, 2, 3]}), path)
    lazy = pm.scan_parquet(path).filter(pm.col("a") > 1)

    def collected(self, *args, **kwargs):
        raise AssertionError("the frame was collected before the query")

    monkeypatch.setattr(pm.LazyFrame, "collect", collected)
    monkeypatch.setattr(pm.LazyFrame, "__arrow_c_stream__", collected)
    assert pm.sql("SELECT sum(a) AS total FROM t", t=lazy).to_arrow().to_pydict() == {"total": [5]}


def test_a_lazy_frame_planned_into_sql_matches_the_collected_path():
    query = "SELECT a, count(*) AS n FROM t GROUP BY a ORDER BY a"
    planned = pm.DataFrame({"a": [1, 2, 2, 3, 3, 3]}).lazy().filter(pm.col("a") > 1)
    collected = pm.DataFrame({"a": [1, 2, 2, 3, 3, 3]}).lazy().filter(pm.col("a") > 1)
    assert pm.sql(query, t=planned).to_arrow().to_pydict() == pm.sql(query, t=pa.table(collected)).to_arrow().to_pydict() == {"a": [2, 3], "n": [2, 3]}


def test_two_lazy_frames_are_tables_in_one_query():
    a = pm.DataFrame({"id": [1, 2], "x": [10, 20]}).lazy()
    b = pm.DataFrame({"id": [1, 2], "y": [100, 200]}).lazy().filter(pm.col("y") > 150)
    rows = pm.sql("SELECT x, y FROM a JOIN b ON a.id = b.id ORDER BY x", a=a, b=b).to_arrow().to_pydict()
    assert rows == {"x": [20], "y": [200]}


def test_a_lazy_frame_is_found_by_name_in_the_caller():
    t = pm.DataFrame({"a": [1, 2, 3]}).lazy().filter(pm.col("a") > 1)
    assert pm.sql("SELECT sum(a) AS total FROM t").to_arrow().to_pydict() == {"total": [5]}


def test_to_arrow_shares_the_engines_buffers():
    df = pm.DataFrame({"a": [1, 2, 3]})
    engine_data = _column_data_address(df._array, 0)
    table = df.to_arrow()
    assert table.column("a").chunk(0).buffers()[1].address == engine_data


def test_the_stream_shares_the_engines_buffers():
    df = pm.DataFrame({"a": [1, 2, 3]})
    engine_data = _column_data_address(df._array, 0)
    table = pa.RecordBatchReader.from_stream(df).read_all()
    assert table.column("a").chunk(0).buffers()[1].address == engine_data


def test_a_taken_frame_or_stream_cannot_be_read_again():
    df = pm.DataFrame({"a": [1]})
    df.to_arrow()
    with pytest.raises(pm.SqlError, match="already taken"):
        df.to_arrow()
    with pytest.raises(pm.SqlError, match="already taken"):
        df.lazy()
    df2 = pm.DataFrame({"a": [1]})
    pa.table(df2)
    with pytest.raises(pm.SqlError, match="already taken"):
        pa.table(df2)
