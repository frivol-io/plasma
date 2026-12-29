import os

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import plasma as pm

orders = pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})


def test_select_and_filter():
    out = pm.from_arrow(orders).filter(pm.col("qty") > 2).select(pm.col("city"), (pm.col("qty") * 2).alias("double")).sort(pm.col("double").desc()).collect()
    assert out.to_pydict() == {"city": ["Lima", "Oslo"], "double": [10, 6]}


def test_chaining_sort_and_limit():
    out = (
        pm.from_arrow(orders)
        .select(pm.col("city"), pm.col("qty"))
        .sort(pm.col("qty").desc())
        .limit(2)
        .collect()
    )
    assert out.to_pydict() == {"city": ["Lima", "Oslo"], "qty": [5, 3]}


def test_limit_with_offset():
    assert pm.from_arrow(pa.table({"a": [1, 2, 3]})).limit(1, offset=1).collect().to_pydict() == {"a": [2]}


def test_group_by_agg():
    out = (
        pm.from_arrow(orders)
        .group_by(pm.col("city"))
        .agg(pm.sum(pm.col("qty")).alias("total"), pm.count().alias("n"), pm.max(pm.col("qty")).alias("m"))
        .sort(pm.col("city"))
        .collect()
    )
    assert out.to_pydict() == {"city": ["Lima", "Oslo"], "total": [5, 5], "n": [1, 2], "m": [5, 3]}


def test_avg_and_min_and_literals_and_cast():
    out = (
        pm.from_arrow(orders)
        .group_by(pm.col("city"))
        .agg(pm.avg(pm.col("qty")).alias("a"), pm.min(pm.col("qty")).alias("m"))
        .select(pm.col("city"), pm.col("a"), (pm.lit(1) + pm.lit(2.5)).alias("k"), pm.col("m").cast("text").alias("mtext"))
        .sort(pm.col("city"))
        .collect()
    )
    assert out.to_pydict() == {"city": ["Lima", "Oslo"], "a": [5.0, 2.5], "k": [3.5, 3.5], "mtext": ["5", "2"]}


def test_boolean_operators():
    out = pm.from_arrow(orders).filter((pm.col("qty") > 2) & ~(pm.col("city") == "Oslo")).collect()
    assert out.to_pydict() == {"city": ["Lima"], "qty": [5]}


def test_from_pandas():
    assert pm.from_pandas(pd.DataFrame({"a": [1, 2]})).collect().num_rows == 2


def test_scan_csv(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text("city,qty\nOslo,2\nLima,5\n")
    out = pm.scan_csv(path).filter(pm.col("qty") > 2).collect()
    assert out.to_pydict() == {"city": ["Lima"], "qty": [5]}
    assert pm.read_csv(path).num_rows == 2


def test_scan_parquet(tmp_path):
    path = tmp_path / "orders.parquet"
    pq.write_table(orders, path)
    out = pm.scan_parquet(path).sort(pm.col("qty")).collect()
    assert out.column("qty").to_pylist() == [2, 3, 5]
    assert pm.read_parquet(path).num_rows == 3


def test_a_missing_column_says_what_exists():
    with pytest.raises(pm.SqlError, match="column nope does not exist"):
        pm.from_arrow(orders).select(pm.col("nope").alias("x")).collect()


def test_a_missing_file_says_to_check_the_path():
    with pytest.raises(pm.SqlError, match="check that the file exists"):
        pm.scan_csv("/nonexistent/orders.csv").collect()


def test_the_plan_is_not_sql():
    frame = pm.from_arrow(orders).filter(pm.col("qty") > 2)
    assert isinstance(frame, pm.LazyFrame)
    assert frame.collect().num_rows == 2
    assert not hasattr(frame, "_query")


def test_expr_json_roundtrip():
    e = (pm.col("qty") * 2).alias("double")
    assert e.to_json() == {"expr": {"Bin": {"op": "*", "args": [{"Col": {"name": "qty"}}, {"Lit": {"value": {"Int": {"value": 2}}}}]}}, "name": "double"}
    assert pm.lit(None).to_json() == '{"Lit":{"value":{"Null":{}}}}'
