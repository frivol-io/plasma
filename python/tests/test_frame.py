import os
import subprocess

import pandas as pd
import pyarrow as pa
import pyarrow.csv
import pyarrow.parquet as pq
import pytest

import plasma as pm

orders = {"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]}


def test_dataframe_from_columns():
    df = pm.DataFrame(orders)
    assert isinstance(df, pm.DataFrame)
    assert df.shape == (3, 2)
    assert df.columns == ["city", "qty"]
    assert len(df) == 3
    assert df.to_pylist() == [
        {"city": "Oslo", "qty": 2},
        {"city": "Lima", "qty": 5},
        {"city": "Oslo", "qty": 3},
    ]


def test_dataframe_from_rows():
    assert pm.DataFrame([{"a": 1}, {"a": 2}]).to_pylist() == [{"a": 1}, {"a": 2}]


def test_dataframe_rejects_ragged_columns():
    with pytest.raises(ValueError, match="different lengths"):
        pm.DataFrame({"a": [1, 2], "b": [1]})


def test_dataframe_rejects_nested_values():
    with pytest.raises(TypeError, match="scalars"):
        pm.DataFrame({"a": [[1, 2]]})


def test_select_and_filter():
    out = (
        pm.DataFrame(orders)
        .lazy()
        .filter(pm.col("qty") > 2)
        .select(pm.col("city"), (pm.col("qty") * 2).alias("double"))
        .sort(pm.col("double").desc())
        .collect()
    )
    assert isinstance(out, pm.DataFrame)
    assert out.to_pylist() == [{"city": "Lima", "double": 10}, {"city": "Oslo", "double": 6}]


def test_chaining_sort_and_limit():
    out = pm.DataFrame(orders).lazy().sort(pm.col("qty"), descending=True).limit(2).collect()
    assert out.to_pylist() == [{"city": "Lima", "qty": 5}, {"city": "Oslo", "qty": 3}]


def test_head_and_limit_with_offset():
    assert pm.DataFrame({"a": [1, 2, 3]}).lazy().limit(1, offset=1).collect().to_pylist() == [{"a": 2}]
    assert pm.DataFrame({"a": [1, 2, 3]}).head(2).to_pylist() == [{"a": 1}, {"a": 2}]


def test_group_by_agg():
    out = (
        pm.DataFrame(orders)
        .lazy()
        .group_by(pm.col("city"))
        .agg(pm.sum(pm.col("qty")).alias("total"), pm.count().alias("n"), pm.max(pm.col("qty")).alias("m"))
        .sort(pm.col("city"))
        .collect()
    )
    assert out.to_pylist() == [
        {"city": "Lima", "total": 5, "n": 1, "m": 5},
        {"city": "Oslo", "total": 5, "n": 2, "m": 3},
    ]


def test_avg_min_literals_and_cast():
    out = (
        pm.DataFrame(orders)
        .lazy()
        .group_by(pm.col("city"))
        .agg(pm.avg(pm.col("qty")).alias("a"), pm.min(pm.col("qty")).alias("m"))
        .select(pm.col("city"), pm.col("a"), (pm.lit(1) + pm.lit(2.5)).alias("k"), pm.col("m").cast("text").alias("mtext"))
        .sort(pm.col("city"))
        .collect()
    )
    assert out.to_pylist() == [
        {"city": "Lima", "a": 5.0, "k": 3.5, "mtext": "5"},
        {"city": "Oslo", "a": 2.5, "k": 3.5, "mtext": "2"},
    ]


def test_boolean_operators():
    out = pm.DataFrame(orders).lazy().filter((pm.col("qty") > 2) & ~(pm.col("city") == "Oslo")).collect()
    assert out.to_pylist() == [{"city": "Lima", "qty": 5}]


def test_from_arrow_and_pandas():
    assert pm.from_arrow(pa.table({"a": [1, 2]})).collect().shape == (2, 1)
    assert pm.from_pandas(pd.DataFrame({"a": [1, 2]})).collect().to_pylist() == [{"a": 1}, {"a": 2}]


def test_to_arrow_roundtrip():
    df = pm.DataFrame(orders)
    assert df.to_arrow().to_pydict() == orders


def test_scan_csv(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text("city,qty\nOslo,2\nLima,5\n")
    assert pm.scan_csv(path).filter(pm.col("qty") > 2).collect().to_pylist() == [{"city": "Lima", "qty": 5}]
    assert pm.read_csv(path).to_pylist() == [{"city": "Oslo", "qty": 2}, {"city": "Lima", "qty": 5}]


def test_scan_parquet(tmp_path):
    path = tmp_path / "orders.parquet"
    pq.write_table(pa.table(orders), path)
    out = pm.scan_parquet(path).sort(pm.col("qty")).collect()
    assert [r["qty"] for r in out.to_pylist()] == [2, 3, 5]
    assert len(pm.read_parquet(path)) == 3


def test_write_csv_and_parquet(tmp_path):
    csv = tmp_path / "out.csv"
    pm.write_csv(orders, csv)
    assert csv.read_text() == "city,qty\nOslo,2\nLima,5\nOslo,3\n"
    assert pm.read_csv(csv).to_pylist() == pm.DataFrame(orders).to_pylist()
    parquet = tmp_path / "out.parquet"
    pm.write_parquet(orders, parquet)
    assert pm.read_parquet(parquet).to_pylist() == pm.DataFrame(orders).to_pylist()
    pm.DataFrame(orders).write_csv(csv)
    assert pm.read_csv(csv).shape == (3, 2)


def test_sink_csv_streams_a_lazy_frame(tmp_path):
    path = tmp_path / "big.csv"
    pm.DataFrame(orders).lazy().filter(pm.col("qty") > 2).sink_csv(path)
    assert path.read_text() == "city,qty\nLima,5\nOslo,3\n"



@pytest.mark.own_memory_limit
@pytest.mark.parametrize("kind", ["csv", "parquet"])
def test_a_sink_writes_a_result_larger_than_the_memory_limit(tmp_path, monkeypatch, kind):
    rows, group = 2_000_000, 100_000
    ids = pa.array(range(rows), pa.int64())
    source = tmp_path / "source.parquet"
    pq.write_table(pa.table({c: ids for c in "abcdef"}), source, row_group_size=group)
    monkeypatch.setenv("PLASMA_MEMORY_LIMIT", "48MiB")
    frame = pm.scan_parquet(source).filter(pm.col("a") >= 10)
    out = tmp_path / f"out.{kind}"
    getattr(frame, f"sink_{kind}")(out)
    monkeypatch.delenv("PLASMA_MEMORY_LIMIT")
    back = pq.read_table(out) if kind == "parquet" else pyarrow.csv.read_csv(out)
    assert back.column("a").to_pylist() == list(range(10, rows))


@pytest.mark.parametrize("kind", ["csv", "parquet"])
def test_a_sink_can_replace_the_file_it_reads(tmp_path, kind):
    path = tmp_path / f"orders.{kind}"
    getattr(pm, f"write_{kind}")(orders, path)
    path.chmod(0o600)
    link = tmp_path / "link"
    link.symlink_to(path)
    getattr(getattr(pm, f"scan_{kind}")(path).filter(pm.col("qty") > 2), f"sink_{kind}")(link)
    assert getattr(pm, f"read_{kind}")(path).to_pylist() == [{"city": "Lima", "qty": 5}, {"city": "Oslo", "qty": 3}]
    assert link.is_symlink()
    assert path.stat().st_mode & 0o777 == 0o600
    assert len(list(tmp_path.iterdir())) == 2


def test_a_sink_writes_to_a_pipe(tmp_path):
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    with subprocess.Popen(["cat", str(pipe)], stdout=subprocess.PIPE, text=True) as reader:
        pm.DataFrame(orders).lazy().sink_csv(pipe)
        assert reader.stdout.read() == "city,qty\nOslo,2\nLima,5\nOslo,3\n"

def test_a_missing_column_says_what_exists():
    with pytest.raises(pm.SqlError, match="column nope does not exist"):
        pm.DataFrame(orders).lazy().select(pm.col("nope")).collect()


def test_a_missing_file_says_to_check_the_path():
    with pytest.raises(pm.SqlError, match="check that the file exists"):
        pm.scan_csv("/nonexistent/orders.csv").collect()


def test_a_taken_frame_cannot_be_reused():
    df = pm.DataFrame({"a": [1]})
    df.to_arrow()
    with pytest.raises(pm.SqlError, match="already taken"):
        df.lazy()


def test_a_frame_over_arrow_runs_more_than_once():
    lf = pm.from_arrow(pa.table({"a": [1, 2], "b": ["a text that is longer than a view", "x"]}))
    explained = lf.explain()
    expected = [{"a": 1, "b": "a text that is longer than a view"}, {"a": 2, "b": "x"}]
    for _ in range(20):
        assert lf.collect().to_pylist() == expected
    assert lf.filter(pm.col("a") < 2).collect().to_pylist() == expected[:1]
    assert lf.explain() == explained


def test_a_frame_whose_rows_were_taken_says_so():
    df = pm.DataFrame({"a": [1, 2]})
    lf = df.lazy()
    df.to_arrow()
    with pytest.raises(pm.SqlError, match="already taken"):
        lf.collect()
    with pytest.raises(pm.SqlError, match="already taken"):
        lf.explain()


def test_expr_json_roundtrip():
    e = (pm.col("qty") * 2).alias("double")
    assert e.to_json() == {"expr": {"Bin": {"op": "*", "args": [{"Col": {"name": "qty"}}, {"Lit": {"value": {"Int": {"value": 2}}}}]}}, "name": "double"}
    assert pm.lit(None).to_json() == '{"Lit":{"value":{"Null":{}}}}'
