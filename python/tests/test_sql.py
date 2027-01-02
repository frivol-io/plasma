import datetime
import gc
import os
import zoneinfo
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

import plasma as pm

cities = pa.table({"city": ["Oslo", "Paris"], "country": ["NO", "FR"]})


def test_finds_a_local_table():
    orders = pa.table({"id": [1, 2, 3], "qty": [4, 5, 6]})
    assert pm.sql("SELECT sum(qty) AS total FROM orders").to_arrow().to_pydict() == {"total": [15]}


def test_finds_a_global_table():
    assert pm.sql("SELECT count(*) AS n FROM cities").to_arrow().to_pydict() == {"n": [2]}


def test_a_local_wins_over_a_global():
    cities = pa.table({"city": ["Lima"], "country": ["PE"]})
    assert pm.sql("SELECT city FROM cities").to_arrow().column("city").to_pylist() == ["Lima"]


def test_an_argument_wins_over_variables():
    orders = pa.table({"qty": [1]})
    other = pa.table({"qty": [10, 20]})
    assert pm.sql("SELECT sum(qty) AS total FROM orders", orders=other).to_arrow().to_pydict() == {"total": [30]}


def test_a_missing_table_names_the_places_searched():
    with pytest.raises(pm.SqlError, match="looked for `nowhere` in the keyword arguments"):
        pm.sql("SELECT * FROM nowhere")


def test_names_in_strings_and_comments_are_not_tables():
    orders = pa.table({"qty": [1, 2]})
    out = pm.sql("SELECT 'cities' AS word, count(*) AS n FROM orders -- cities\n/* cities */")
    assert out.to_arrow().to_pydict() == {"word": ["cities"], "n": [2]}


def test_a_quoted_name_finds_a_variable_with_capitals():
    Orders = pa.table({"qty": [3]})
    assert pm.sql('SELECT qty FROM "Orders"').to_arrow().to_pydict() == {"qty": [3]}


def test_pandas_frames_and_record_batches_are_tables():
    people = pd.DataFrame({"name": ["ann", "bob"], "age": [31, 42]})
    pets = pa.record_batch({"owner": ["bob"], "pet": ["cat"]})
    out = pm.sql("SELECT name, pet FROM people JOIN pets ON name = owner")
    assert out.to_pandas().to_dict("list") == {"name": ["bob"], "pet": ["cat"]}


def test_a_table_with_several_batches():
    chunked = pa.Table.from_batches([pa.record_batch({"x": [1, 2]}), pa.record_batch({"x": [3]})])
    assert pm.sql("SELECT sum(x) AS s FROM chunked").to_arrow().to_pydict() == {"s": [6]}


def test_a_result_is_a_table_for_the_next_query():
    orders = pa.table({"city": ["Oslo", "Oslo", "Lima"], "qty": [1, 2, 3]})
    totals = pm.sql("SELECT city, sum(qty) AS total FROM orders GROUP BY city")
    assert pm.sql("SELECT city FROM totals WHERE total > 2 ORDER BY city").to_arrow().column("city").to_pylist() == ["Lima", "Oslo"]
    totals.to_arrow()
    assert pm.sql("SELECT count(*) AS n FROM totals").to_arrow().to_pydict() == {"n": [2]}


def test_files_by_path(tmp_path):
    parquet = tmp_path / "sales.parquet"
    pq.write_table(pa.table({"item": ["a", "b", "a"], "qty": [2, 5, 3]}), parquet)
    csv = tmp_path / "items.csv"
    csv.write_text("item,label\na,Apple\nb,Banana\n")
    out = pm.sql(
        "SELECT label, sum(qty) AS total FROM sales JOIN items USING (item) GROUP BY label ORDER BY label",
        sales=parquet,
        items=str(csv),
    )
    assert out.to_arrow().to_pydict() == {"label": ["Apple", "Banana"], "total": [5, 5]}



def test_a_large_csv_file_with_line_ends_in_quotes_reads_whole(tmp_path):
    csv = tmp_path / "notes.csv"
    rows = 100_000
    with csv.open("w") as f:
        f.write("id,note\n")
        for i in range(rows):
            f.write(f'{i},"line {i}\nnext, with ""quotes"""\n')
    assert csv.stat().st_size > 2 << 20
    out = pm.sql("SELECT count(*) AS n, sum(id) AS s, max(note) AS last FROM notes", notes=str(csv)).to_arrow()
    assert out.to_pydict() == {"n": [rows], "s": [rows * (rows - 1) // 2], "last": ['line 99999\nnext, with "quotes"']}


def _spill_files():
    tmp = Path(os.environ.get("TMPDIR", "/tmp"))
    return sorted(tmp.glob(f".plasma-spill.blood-tmp-{os.getpid()}-*"))


def test_scanning_row_groups_that_together_exceed_the_memory_limit(tmp_path, monkeypatch):
    path = tmp_path / "wide.parquet"
    ids = np.arange(2_000_000, dtype=np.int64)
    pq.write_table(pa.table({c: ids for c in "abcdef"}), path, row_group_size=100_000)
    monkeypatch.setenv("PLASMA_MEMORY_LIMIT", "48MiB")
    batches = pm.sql("SELECT * FROM t WHERE a >= 10", t=str(path)).to_reader()
    assert np.array_equal(np.concatenate([b.column("f").to_numpy() for b in batches]), ids[10:])


def test_sorting_more_rows_than_the_memory_limit_streams_them_in_order(tmp_path, monkeypatch):
    path = tmp_path / "keys.parquet"
    rows = 2_000_000
    keys = np.arange(rows, dtype=np.int64) * 7919 % rows
    pq.write_table(pa.table({"k": keys, "v": keys % 13}), path, row_group_size=50_000)
    monkeypatch.setenv("PLASMA_MEMORY_LIMIT", "16MiB")
    before = _spill_files()
    out = pa.Table.from_batches(list(pm.sql("SELECT k, v FROM t ORDER BY v, k DESC", t=str(path)).to_reader()))
    want = keys[np.lexsort((-keys, keys % 13))]
    assert np.array_equal(out.column("k").to_numpy(), want)
    assert np.array_equal(out.column("v").to_numpy(), want % 13)
    first = next(iter(pm.sql("SELECT k FROM t ORDER BY k", t=str(path)).to_reader()))
    assert first.column("k")[0].as_py() == 0
    gc.collect()
    assert _spill_files() == before


def test_window_functions_over_more_rows_than_the_memory_limit_spill(tmp_path, monkeypatch):
    path = tmp_path / "keys.parquet"
    rows = 2_000_000
    keys = np.arange(rows, dtype=np.int64) * 7919 % rows
    pq.write_table(pa.table({"k": keys}), path, row_group_size=50_000)
    monkeypatch.setenv("PLASMA_MEMORY_LIMIT", "16MiB")
    before = _spill_files()
    query = (
        "SELECT k, row_number() OVER (PARTITION BY k % 1000 ORDER BY k) AS n, "
        "sum(k) OVER (PARTITION BY k % 1000 ORDER BY k ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS s FROM t"
    )
    out = pa.Table.from_batches(list(pm.sql(query, t=str(path)).to_reader()))
    k = out.column("k").to_numpy()
    n = k // 1000 + 1
    assert np.array_equal(np.sort(k), np.arange(rows))
    assert np.array_equal(out.column("n").to_numpy(), n)
    assert np.array_equal(out.column("s").to_numpy(), np.where(n > 1, 2 * k - 1000, k))
    gc.collect()
    assert _spill_files() == before


def test_aggregates_of_two_columns_next_to_others_are_the_same_after_a_spill(tmp_path, monkeypatch):
    path = tmp_path / "keys.parquet"
    rows = 2_000_000
    keys = np.arange(rows, dtype=np.int64) * 7919 % rows
    table = pa.table({"g": keys % 500_000, "x": keys / 7, "y": keys % 1013 / 1.0, "z": keys % 5 / 1.0})
    pq.write_table(table, path, row_group_size=50_000)
    query = "SELECT g, covar_pop(x, y) AS c, sum(z) AS s, median(y) AS m FROM t GROUP BY g"
    want = pm.sql(query, t=str(path)).to_arrow().sort_by("g")
    monkeypatch.setenv("PLASMA_MEMORY_LIMIT", "48MiB")
    out = pa.Table.from_batches(list(pm.sql(query, t=str(path)).to_reader())).sort_by("g")
    for name in want.column_names:
        assert np.allclose(out.column(name).to_numpy(), want.column(name).to_numpy())


def test_arg_max_of_more_groups_than_the_memory_limit_spills(tmp_path, monkeypatch):
    path = tmp_path / "keys.parquet"
    rows = 2_000_000
    keys = np.arange(rows, dtype=np.int64) * 7919 % rows
    table = pa.table({"g": keys % 500_000, "k": keys, "s": pc.cast(pa.array(keys * 3), pa.string())})
    pq.write_table(table, path, row_group_size=50_000)
    monkeypatch.setenv("PLASMA_MEMORY_LIMIT", "48MiB")
    before = _spill_files()
    query = "SELECT g, arg_max(s, k) AS hi, arg_min(k, -k) AS k FROM t GROUP BY g"
    out = pa.Table.from_batches(list(pm.sql(query, t=str(path)).to_reader()))
    g = out.column("g").to_numpy()
    assert np.array_equal(np.sort(g), np.arange(500_000))
    assert np.array_equal(out.column("k").to_numpy(), g + 1_500_000)
    assert np.array_equal(pc.cast(out.column("hi"), pa.int64()).to_numpy(), (g + 1_500_000) * 3)
    gc.collect()
    assert _spill_files() == before


def test_a_union_of_more_rows_than_the_memory_limit_streams_from_disk(tmp_path, monkeypatch):
    path = tmp_path / "keys.parquet"
    rows = 2_000_000
    keys = np.arange(rows, dtype=np.int64) * 7919 % rows
    pq.write_table(pa.table({"k": keys}), path, row_group_size=50_000)
    monkeypatch.setenv("PLASMA_MEMORY_LIMIT", "16MiB")
    before = _spill_files()
    query = "SELECT k FROM t UNION ALL SELECT k + 7 FROM t"
    out = np.concatenate([b.column(0).to_numpy() for b in pm.sql(query, t=str(path)).to_reader()])
    assert np.array_equal(np.sort(out), np.sort(np.concatenate([keys, keys + 7])))
    first = next(iter(pm.sql(query, t=str(path)).to_reader()))
    assert first.num_rows > 0
    gc.collect()
    assert _spill_files() == before


def test_joining_tables_larger_than_the_memory_limit_spills_by_partition(tmp_path, monkeypatch):
    rows = 2_000_000
    keys = np.arange(rows, dtype=np.int64) * 7919 % rows
    left, right = tmp_path / "left.parquet", tmp_path / "right.parquet"
    pq.write_table(pa.table({"k": keys, "v": keys % 13}), left, row_group_size=50_000)
    pq.write_table(pa.table({"k": np.arange(rows, dtype=np.int64), "w": np.arange(rows, dtype=np.int64) % 7}), right, row_group_size=50_000)
    monkeypatch.setenv("PLASMA_MEMORY_LIMIT", "16MiB")
    before = _spill_files()
    query = "SELECT count(*) AS n, sum(l.v * r.w) AS s FROM l JOIN r ON l.k = r.k WHERE r.w > 0"
    out = pm.sql(query, l=str(left), r=str(right)).to_arrow()
    k = np.arange(rows, dtype=np.int64)
    hit = k % 7 > 0
    assert out.to_pydict() == {"n": [int(hit.sum())], "s": [int(((k % 13) * (k % 7))[hit].sum())]}
    full = "SELECT count(*) AS n, count(l.k) AS nl, count(r.k) AS nr FROM l FULL JOIN r ON l.k = r.k + 1000000"
    out = pm.sql(full, l=str(left), r=str(right)).to_arrow()
    assert out.to_pydict() == {"n": [rows + rows // 2], "nl": [rows], "nr": [rows]}
    assert _spill_files() == before


def test_the_rows_of_a_join_larger_than_the_memory_limit_stream_from_disk(tmp_path, monkeypatch):
    rows = 2_000_000
    keys = np.arange(rows, dtype=np.int64) * 7919 % rows
    left, right = tmp_path / "left.parquet", tmp_path / "right.parquet"
    pq.write_table(pa.table({"k": keys}), left, row_group_size=50_000)
    pq.write_table(pa.table({"k": np.arange(rows, dtype=np.int64), "w": np.arange(rows, dtype=np.int64) % 7}), right, row_group_size=50_000)
    monkeypatch.setenv("PLASMA_MEMORY_LIMIT", "16MiB")
    before = _spill_files()
    query = "SELECT l.k, r.w FROM l JOIN r ON l.k = r.k"
    batches = list(pm.sql(query, l=str(left), r=str(right)).to_reader())
    k = np.concatenate([b.column(0).to_numpy() for b in batches])
    w = np.concatenate([b.column(1).to_numpy() for b in batches])
    assert np.array_equal(np.sort(k), np.arange(rows)) and np.array_equal(w, k % 7)
    first = next(iter(pm.sql(query, l=str(left), r=str(right)).to_reader()))
    assert first.num_rows > 0
    limited = f"{query} ORDER BY l.k LIMIT 1500000 OFFSET 100000"
    out = pm.sql(limited, l=str(left), r=str(right)).to_arrow()
    k = out.column(0).to_numpy()
    assert np.array_equal(k, np.arange(100_000, 1_600_000)) and np.array_equal(out.column(1).to_numpy(), k % 7)
    gc.collect()
    assert _spill_files() == before


def test_empty_results_keep_their_columns():
    orders = pa.table({"id": [1]})
    out = pm.sql("SELECT id FROM orders WHERE id > 5")
    assert out.num_rows == 0
    assert out.columns == ["id"]
    assert out.to_arrow().num_rows == 0


def test_a_wrong_argument_type_is_refused():
    with pytest.raises(TypeError, match="table `orders` is a int"):
        pm.sql("SELECT 1 FROM orders", orders=5)


def test_engine_errors_are_sql_errors():
    with pytest.raises(pm.SqlError, match="syntax error"):
        pm.sql("SELEC 1")


def test_a_result_hands_out_its_batches_one_at_a_time():
    data = pa.Table.from_batches([pa.record_batch({"x": list(range(i * 3, i * 3 + 3))}) for i in range(4)])
    result = pm.sql("SELECT x FROM data", data=data)
    assert result.num_rows == 12 and result.columns == ["x"]
    reader = result.to_reader()
    batches = list(reader)
    assert [b.num_rows for b in batches] == [3, 3, 3, 3]
    assert sorted(v for b in batches for v in b.column(0).to_pylist()) == list(range(12))
    with pytest.raises(pm.SqlError, match="have been read already"):
        result.to_reader()
    with pytest.raises(pm.SqlError, match="have been read already"):
        result.to_arrow()


def test_a_result_is_an_arrow_stream():
    result = pm.sql("SELECT 1 AS one, 'a' AS letter")
    assert pa.table(result).to_pydict() == {"one": [1], "letter": ["a"]}


def test_a_kept_result_can_be_read_and_used_again():
    result = pm.sql("SELECT 2 AS n")
    assert result.to_arrow().to_pydict() == {"n": [2]}
    assert result.to_arrow().to_pydict() == {"n": [2]}
    assert [b.num_rows for b in result.to_reader()] == [1]
    assert pm.sql("SELECT n * 10 AS m FROM r", r=result).to_arrow().to_pydict() == {"m": [20]}


def test_a_result_used_as_a_table_is_still_readable():
    first = pm.sql("SELECT 3 AS n")
    second = pm.sql("SELECT n + 1 AS m FROM first")
    assert second.to_arrow().to_pydict() == {"m": [4]}
    assert first.to_arrow().to_pydict() == {"n": [3]}


def test_a_read_result_is_not_a_table():
    first = pm.sql("SELECT 3 AS n")
    list(first.to_reader())
    with pytest.raises(pm.SqlError, match="has been read already"):
        pm.sql("SELECT n FROM first")


def test_min_max_and_count_come_from_the_parquet_statistics(tmp_path):
    path = tmp_path / "nums.parquet"
    table = pa.table({"x": [5, 1, 9, None, 3], "s": ["b", "a", "c", "d", None]})
    pq.write_table(table, path, row_group_size=2)
    out = pm.sql(
        "SELECT min(x) AS lo, max(x) AS hi, count(*) AS n, count(x) AS nx, min(s) AS slo, max(s) AS shi FROM t",
        t=str(path),
    ).to_arrow().to_pydict()
    assert out == {"lo": [1], "hi": [9], "n": [5], "nx": [4], "slo": ["a"], "shi": ["d"]}


def test_min_max_count_over_several_row_groups_and_a_filter(tmp_path):
    path = tmp_path / "nums.parquet"
    keys = np.arange(1_000, dtype=np.int64) * 7 % 1_000
    pq.write_table(pa.table({"k": keys}), path, row_group_size=100)
    out = pm.sql("SELECT min(k) AS lo, max(k) AS hi, count(*) AS n, count(k) AS nk FROM t", t=str(path)).to_arrow().to_pydict()
    assert out == {"lo": [0], "hi": [999], "n": [1_000], "nk": [1_000]}
    # A filter the statistics answer decides the rows, and one they cannot.
    assert pm.sql("SELECT count(*) AS n FROM t WHERE k > 1_000", t=str(path)).to_arrow().to_pydict() == {"n": [0]}
    assert pm.sql("SELECT count(*) AS n FROM t WHERE k >= 0", t=str(path)).to_arrow().to_pydict() == {"n": [1_000]}
    assert pm.sql("SELECT min(k) AS lo FROM t WHERE k > 500", t=str(path)).to_arrow().to_pydict() == {"lo": [501]}


def test_min_max_count_on_a_file_without_statistics(tmp_path):
    path = tmp_path / "nums.parquet"
    pq.write_table(pa.table({"x": [5, 1, 9, None, 3]}), path, row_group_size=2, write_statistics=False)
    out = pm.sql("SELECT min(x) AS lo, max(x) AS hi, count(*) AS n, count(x) AS nx FROM t", t=str(path)).to_arrow().to_pydict()
    assert out == {"lo": [1], "hi": [9], "n": [5], "nx": [4]}


def test_min_max_of_an_all_null_column(tmp_path):
    path = tmp_path / "nulls.parquet"
    pq.write_table(pa.table({"x": pa.array([None, None], type=pa.int64())}), path)
    out = pm.sql("SELECT min(x) AS lo, max(x) AS hi, count(*) AS n, count(x) AS nx FROM t", t=str(path)).to_arrow().to_pydict()
    assert out == {"lo": [None], "hi": [None], "n": [2], "nx": [0]}


def test_dictionary_encoded_string_columns_answer_queries(tmp_path):
    from collections import Counter

    path = tmp_path / "tags.parquet"
    rows = 5_000
    tags = [None if i % 11 == 0 else f"tag {i % 7}" for i in range(rows)]
    pq.write_table(pa.table({"id": list(range(rows)), "tag": tags}), path)

    counts = Counter(t for t in tags if t is not None)
    want_counts = {tag: counts[tag] for tag in sorted(counts)}
    out = pm.sql("SELECT tag, count(*) AS n FROM t WHERE tag IS NOT NULL GROUP BY tag ORDER BY tag", t=str(path)).to_arrow().to_pydict()
    assert out == {"tag": list(want_counts), "n": list(want_counts.values())}

    hits = [i for i in range(rows) if tags[i] == "tag 3"]
    out = pm.sql("SELECT id FROM t WHERE tag = 'tag 3' ORDER BY id", t=str(path)).to_arrow().column("id").to_pylist()
    assert out == hits

    nulls = [i for i in range(rows) if tags[i] is None]
    out = pm.sql("SELECT id FROM t WHERE tag IS NULL ORDER BY id", t=str(path)).to_arrow().column("id").to_pylist()
    assert out == nulls

    out = pm.sql(
        "SELECT a.tag, count(*) AS n FROM t a JOIN t b ON a.tag = b.tag WHERE b.id < 40 GROUP BY a.tag ORDER BY a.tag",
        t=str(path),
    ).to_arrow()
    per_tag = Counter(tags[i] for i in range(40) if tags[i] is not None)
    assert out.column("tag").to_pylist() == sorted(per_tag)
    assert out.column("n").to_pylist() == [per_tag[tag] * sum(1 for t in tags if t == tag) for tag in sorted(per_tag)]

    out = pm.sql("SELECT tag FROM t WHERE tag IS NOT NULL ORDER BY tag, id LIMIT 5", t=str(path)).to_arrow().column("tag").to_pylist()
    assert out == sorted(t for t in tags if t is not None)[:5]


def test_repeated_scans_of_one_file_in_one_session(tmp_path):
    parquet = tmp_path / "sales.parquet"
    pq.write_table(pa.table({"item": ["a", "b", "a", "b"], "qty": [2, 5, 3, 7]}), parquet)
    script = tmp_path / "q.sql"
    script.write_text(
        "SELECT sum(qty) AS total FROM sales;\n"
        "SELECT item, sum(qty) AS s FROM sales GROUP BY item ORDER BY item;\n"
        "SELECT count(*) AS n FROM sales WHERE qty > 2;\n"
    )
    out = pm.run_script(script, dir=str(tmp_path / "data"), files=[{"name": "sales", "path": str(parquet)}])
    assert out.to_pydict() == {"n": [3]}
    assert pm.sql("SELECT sum(qty) AS total FROM sales", sales=parquet).to_arrow().to_pydict() == {"total": [17]}
    assert (
        pm.sql("SELECT item, sum(qty) AS s FROM sales GROUP BY item ORDER BY item", sales=parquet)
        .to_arrow()
        .to_pydict()
        == {"item": ["a", "b"], "s": [5, 12]}
    )


@pytest.mark.parametrize("name", ["Europe/Amsterdam", "America/Sao_Paulo", "Africa/Casablanca", "Asia/Gaza", "Pacific/Apia"])
def test_at_time_zone_agrees_with_zoneinfo(name):
    zone = zoneinfo.ZoneInfo(name)
    start = datetime.datetime(1900, 1, 1, tzinfo=datetime.timezone.utc)
    points = [start + datetime.timedelta(hours=2503 * i) for i in range(2000)]
    t = pa.table({"at": pa.array(points, pa.timestamp("us", tz="UTC"))})
    clock = [p.astimezone(zone).replace(tzinfo=None, fold=0) for p in points]
    # Python's fold=1 is the second of two equal local times, which SQL takes.
    back = [c.replace(tzinfo=zone, fold=1).astimezone(datetime.timezone.utc) for c in clock]
    got = pa.table(
        pm.sql(f"SELECT at AT TIME ZONE '{name}' AS clock, at AT TIME ZONE '{name}' AT TIME ZONE '{name}' AS back FROM t", t=t)
    )
    assert got["clock"].to_pylist() == clock
    assert got["back"].to_pylist() == back


def test_aggregates_with_filter_over_a_parquet_file(tmp_path):
    path = tmp_path / "numbers.parquet"
    pq.write_table(pa.table({"k": [i % 3 for i in range(300_000)], "v": list(range(300_000))}), path, row_group_size=50_000)
    whole = pm.sql("SELECT count(*) FILTER (WHERE v < 10) AS n, max(v) FILTER (WHERE k = 0) AS top, max(v) AS all FROM t", t=path)
    assert whole.to_arrow().to_pylist() == [{"n": 10, "top": 299_997, "all": 299_999}]
    grouped = pm.sql("SELECT k, count(*) FILTER (WHERE v < 10) AS n, min(v) FILTER (WHERE v >= 299998) AS lo FROM t GROUP BY k ORDER BY k", t=path)
    assert grouped.to_arrow().to_pylist() == [{"k": 0, "n": 4, "lo": None}, {"k": 1, "n": 3, "lo": 299_998}, {"k": 2, "n": 3, "lo": 299_999}]


def test_boolean_and_covariance_aggregates_in_many_groups():
    rng = np.random.default_rng(11)
    frame = pd.DataFrame({"k": rng.integers(0, 20_000, 100_000), "b": rng.random(100_000) < 0.7, "x": 1e9 + rng.integers(0, 99, 100_000), "y": rng.random(100_000)})
    out = pm.sql(
        "SELECT k, bool_and(b) AS every_b, bool_or(b) AS some_b, covar_pop(x, y) AS c, stddev_pop(x) AS s FROM t GROUP BY k ORDER BY k", t=pa.Table.from_pandas(frame)
    ).to_pandas()
    groups = frame.groupby("k")
    assert out["every_b"].tolist() == groups["b"].all().tolist()
    assert out["some_b"].tolist() == groups["b"].any().tolist()
    near = frame.assign(x=frame["x"] - 1e9, xy=(frame["x"] - 1e9) * frame["y"]).groupby("k")
    np.testing.assert_allclose(out["c"], near["xy"].mean() - near["x"].mean() * near["y"].mean(), atol=1e-6)
    np.testing.assert_allclose(out["s"], near["x"].std(ddof=0), atol=1e-6)


def test_variance_and_boolean_aggregates_of_wide_frames(monkeypatch):
    monkeypatch.setenv("PLASMA_MEMORY_LIMIT", "16MiB")
    rng = np.random.default_rng(4)
    x, b = 1e9 + rng.integers(0, 1000, 3000) / 8, rng.random(3000) < 0.995
    t = pa.table({"id": range(3000), "x": x, "b": b})
    out = pm.sql(
        "SELECT stddev_pop(x) OVER w AS s, bool_and(b) OVER w AS a, var_pop(x) OVER (ORDER BY id) AS r FROM t"
        " WINDOW w AS (ORDER BY id ROWS BETWEEN 700 PRECEDING AND 300 FOLLOWING) ORDER BY id",
        t=t,
    ).to_arrow().to_pydict()
    for row in range(0, 3000, 97):
        frame = slice(max(0, row - 700), row + 301)
        assert out["s"][row] == pytest.approx((x[frame] - 1e9).std())
        assert out["a"][row] == b[frame].all()
        assert out["r"][row] == pytest.approx((x[: row + 1] - 1e9).var())


def test_bit_and_product_aggregates_in_many_groups():
    rng = np.random.default_rng(3)
    frame = pd.DataFrame({"k": rng.integers(0, 20_000, 100_000), "v": rng.integers(-(2**40), 2**40, 100_000), "x": rng.uniform(0.5, 2, 100_000)})
    out = pm.sql(
        "SELECT k, bit_and(v) AS a, bit_or(v) AS o, bit_xor(v) AS e, product(x) AS p FROM t GROUP BY k ORDER BY k", t=pa.Table.from_pandas(frame)
    ).to_pandas()
    ordered = frame.sort_values("k", kind="stable")
    starts = np.flatnonzero(np.diff(ordered["k"], prepend=-1))
    for name, func in [("a", np.bitwise_and), ("o", np.bitwise_or), ("e", np.bitwise_xor)]:
        assert out[name].tolist() == func.reduceat(ordered["v"].to_numpy(), starts).tolist()
    np.testing.assert_allclose(out["p"], np.multiply.reduceat(ordered["x"].to_numpy(), starts))


def test_quantiles_in_many_groups_agree_with_pandas():
    rng = np.random.default_rng(8)
    frame = pd.DataFrame({"k": rng.integers(0, 5_000, 60_000), "x": rng.normal(size=60_000)})
    out = pm.sql(
        "SELECT k, quantile_cont(x, 0.1) AS low, percentile_cont(0.1) WITHIN GROUP (ORDER BY x DESC) AS high FROM t GROUP BY k ORDER BY k",
        t=pa.Table.from_pandas(frame),
    ).to_pandas()
    groups = frame.groupby("k")["x"]
    np.testing.assert_allclose(out["low"], groups.quantile(0.1))
    np.testing.assert_allclose(out["high"], groups.quantile(0.9))


def test_mode_in_many_groups_agrees_with_pandas():
    rng = np.random.default_rng(9)
    frame = pd.DataFrame({"k": rng.integers(0, 5_000, 60_000), "x": rng.integers(0, 9, 60_000)})
    out = pm.sql("SELECT k, mode(x) AS x FROM t GROUP BY k ORDER BY k", t=pa.Table.from_pandas(frame)).to_pandas()
    assert out["x"].tolist() == [v.mode()[0] for _, v in frame.groupby("k")["x"]]


def test_string_agg_in_many_groups_agrees_with_pandas():
    rng = np.random.default_rng(10)
    n = 60_000
    frame = pd.DataFrame({"k": rng.integers(0, 5_000, n), "t": rng.integers(0, 99, n).astype(str), "x": rng.permutation(n)})
    out = pm.sql("SELECT k, string_agg(t, '; ' ORDER BY x DESC) AS t FROM t GROUP BY k ORDER BY k", t=pa.Table.from_pandas(frame)).to_pandas()
    wanted = frame.sort_values("x", ascending=False).groupby("k")["t"].agg("; ".join)
    assert out["t"].tolist() == wanted.tolist()


def test_a_result_that_failed_halfway_fails_again(tmp_path):
    numbers = tmp_path / "numbers.parquet"
    pq.write_table(pa.table({"n": range(400_000)}), numbers, row_group_size=1000)
    result = pm.sql("SELECT 10 / (n - 399999) AS x FROM numbers", numbers=numbers)
    for read in (lambda: result.num_rows, lambda: result.num_rows, result.to_arrow):
        with pytest.raises(pm.SqlError, match="division by zero"):
            read()


def test_entropy_mad_and_sem_in_many_groups_agree_with_pandas():
    rng = np.random.default_rng(11)
    cents = rng.integers(-900, 900, 60_000)
    frame = pd.DataFrame({"k": rng.integers(0, 5_000, 60_000), "x": cents / 100})
    table = pa.table({"k": frame["k"], "x": pa.array(cents / 100).cast(pa.decimal128(10, 2))})
    query = "SELECT k, entropy(x) AS e, mad(x) AS m, sem(x) AS s FROM t GROUP BY k ORDER BY k"
    groups = frame.groupby("k")["x"]
    shares = frame.groupby(["k", "x"]).size() / frame.groupby("k").size()
    for t in (table, pa.Table.from_pandas(frame)):
        out = pm.sql(query, t=t).to_pandas()
        np.testing.assert_allclose(out["e"], -(shares * np.log2(shares)).groupby("k").sum(), atol=1e-12)
        np.testing.assert_allclose(out["m"], groups.apply(lambda v: (v - v.median()).abs().median()), atol=1e-12)
        np.testing.assert_allclose(out["s"], groups.sem(ddof=0), atol=1e-12)
