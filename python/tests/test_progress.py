import io
import re

import pytest

import plasma as pm
from plasma import _progress

LINE = re.compile(r"\[#*\.*\] +\d+% of the rows read, step \d+ of \d+, \d+\.\d s *")


@pytest.fixture
def at_once(monkeypatch):
    monkeypatch.setattr(_progress, "_WAIT", 0.001)
    monkeypatch.setattr(_progress, "_EVERY", 0.001)


@pytest.fixture(scope="module")
def numbers(tmp_path_factory):
    path = tmp_path_factory.mktemp("progress") / "numbers.csv"
    path.write_text("a,b\n" + "".join(f"{i % 50000},{i}\n" for i in range(400_000)))
    return path


def grouped(path):
    return pm.scan_csv(path).group_by(pm.col("a")).agg(pm.sum(pm.col("b")).alias("s")).sort(pm.col("a"))


def shares(text):
    lines = [line for line in text.replace("\n", "\r").split("\r") if line]
    assert lines and all(LINE.fullmatch(line) for line in lines), lines
    return [int(re.search(r"(\d+)%", line)[1]) for line in lines]


def test_the_bar_grows_to_the_end(at_once, numbers, tmp_path):
    for run in (lambda lf: lf.collect(), lambda lf: lf.sink_csv(tmp_path / "out.csv")):
        out = io.StringIO()
        with pm.progress(file=out):
            run(grouped(numbers))
        seen = shares(out.getvalue())
        assert seen == sorted(seen) and seen[-1] == 100
        assert out.getvalue().endswith("\n")


def test_sql_shows_a_bar_also_while_its_rows_are_read(at_once, numbers):
    out = io.StringIO()
    with pm.progress(file=out):
        result = pm.sql("SELECT a + 1 AS a, b FROM t WHERE b >= 0", t=numbers)
    assert result.to_arrow().num_rows == 400_000
    assert shares(out.getvalue())[-1] == 100


def test_a_short_query_shows_nothing_and_neither_does_one_outside_the_block(numbers, at_once, monkeypatch, capsys):
    grouped(numbers).collect()
    assert capsys.readouterr().err == ""
    monkeypatch.setattr(_progress, "_WAIT", 60)
    with pm.progress():
        pm.DataFrame({"a": [1]}).lazy().collect()
    assert capsys.readouterr().err == ""


def test_a_query_that_fails_keeps_its_error_and_ends_the_line(at_once, numbers):
    out = io.StringIO()
    with pm.progress(file=out):
        with pytest.raises(pm.SqlError, match="division by zero"):
            pm.sql("SELECT sum(b / (b - 399999)) AS x FROM t", t=numbers)
    assert out.getvalue() == "" or out.getvalue().endswith("\n")


def test_blocks_nest_and_end():
    a, b = pm.progress(), pm.progress()
    with a:
        with b:
            assert _progress._active.get() is b
        assert _progress._active.get() is a
    assert _progress._active.get() is None


def test_a_query_without_tables_counts_its_steps():
    assert _progress._line((2, 1, 0, 0), 1.25).startswith("[###############...............]  50% of the steps done, step 2 of 2")
