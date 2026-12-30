"""Unit tests for the differential harness, with fake engines (no reference engine needed)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402

import generated  # noqa: E402
import harness  # noqa: E402
import wire  # noqa: E402
from harness import (  # noqa: E402
    CaseResult,
    Report,
    classify_query,
    collect_files,
    load_skip_list,
    minimize_sql,
    print_report,
    run_slt_file,
    skip_reason_for,
)

HERE = Path(__file__).parent


class FakePlasma:
    """Stands in for PlasmaSide: answers from dicts, sql -> rows for queries, sql -> error."""

    def __init__(self, queries=None, statements=None):
        self.queries = queries or {}
        self.statements = statements or {}

    def statement(self, sql):
        if sql in self.statements and self.statements[sql] is not None:
            raise self.statements[sql]

    def query(self, sql):
        if sql in self.queries:
            result = self.queries[sql]
            if isinstance(result, Exception):
                return [], [], f"{type(result).__name__}: {result}"
            cols, rows = result
            return cols, [wire.encode_row(r) for r in rows], None
        raise AssertionError(f"unexpected query: {sql}")

    def reference_sql(self, sql):
        return sql

    def tables(self):
        return {}


class FakeReference:
    """Stands in for ReferenceSession: sql -> (columns, encoded rows, error)."""

    def __init__(self, queries=None):
        self.queries = queries or {}
        self.registered: list[str] = []

    def register(self, name, arrow_b64):
        self.registered.append(name)

    def query(self, sql):
        result = self.queries.get(sql)
        if result is None:
            return [], [], "no such query"
        if isinstance(result, Exception):
            return [], [], f"{type(result).__name__}: {result}"
        cols, rows = result
        return cols, [wire.encode_row(r) for r in rows], None

    def close(self):
        pass


def write_test(tmp_path, text):
    p = tmp_path / "x.test"
    p.write_text(text, encoding="utf-8")
    return p


# --- wire: type-aware comparison ---


def test_value_equal_numeric_family() -> None:
    assert wire.value_equal(wire.encode_value(1), wire.encode_value(1.0))
    assert wire.value_equal(wire.encode_value(True), wire.encode_value(1))
    assert wire.value_equal(wire.encode_value(0.1 + 0.2), wire.encode_value(0.3))
    assert not wire.value_equal(wire.encode_value(1), wire.encode_value(1.1))
    assert not wire.value_equal(wire.encode_value("1"), wire.encode_value(1))
    assert not wire.value_equal(wire.encode_value(None), wire.encode_value(0))
    assert wire.value_equal(wire.encode_value(None), wire.encode_value(None))


def test_compare_rows_is_order_insensitive_multiset() -> None:
    a = [wire.encode_row((1, "x")), wire.encode_row((2, None)), wire.encode_row((1, "x"))]
    b = [wire.encode_row((2, None)), wire.encode_row((1.0, "x")), wire.encode_row((1, "x"))]
    assert wire.compare_rows(a, b) is None
    detail = wire.compare_rows(a, b + [wire.encode_row((3, "z"))])
    assert detail is not None and "row count differs: 3 vs 4" in detail
    detail = wire.compare_rows(a, [wire.encode_row((9, "q"))])
    assert detail is not None and "unmatched" in detail


# --- classify and minimize ---


def test_classify_query_kinds() -> None:
    assert classify_query([], [], "e1", [], [], "e2") == ("agree", "both engines error")
    status, detail = classify_query([], [], "e1", ["a"], [wire.encode_row((1,))], None)
    assert status == "mismatch" and detail.startswith("plasma-error")
    status, detail = classify_query(["a"], [wire.encode_row((1,))], None, ["a"], [], "e2")
    assert status == "mismatch" and detail.startswith("reference-error")
    status, _ = classify_query(["a"], [wire.encode_row((1,))], None, ["a", "b"], [], None)
    assert status == "mismatch"


def test_minimize_sql_removes_until_judge_fails() -> None:
    calls = []

    def judge(sql):
        calls.append(sql)
        return "needle" in sql

    assert minimize_sql("SELECT needle + 1 -- hay", judge) == "needle"
    assert len(calls) > 3


def test_minimize_sql_stops_when_judge_raises() -> None:
    def judge(sql):
        raise RuntimeError("engine died")

    assert minimize_sql("SELECT 1", judge) == "SELECT 1"


# --- skip list and file collection ---


def test_skip_reason_for_line_file_and_dir() -> None:
    skips = {"tests/a/b.test:12": "line", "tests/a/c.test": "file", "tests/d/": "dir"}
    assert skip_reason_for("tests/a/b.test:12", "tests/a/b.test", skips) == "line"
    assert skip_reason_for("tests/a/b.test:99", "tests/a/b.test", skips) is None
    assert skip_reason_for("tests/a/c.test:1", "tests/a/c.test", skips) == "file"
    assert skip_reason_for("tests/d/e.test:1", "tests/d/e.test", skips) == "dir"


def test_load_skip_list_roundtrip(tmp_path) -> None:
    p = tmp_path / "skip.list"
    p.write_text("# comment\n\ntests/x.test:3 # reason here\ngenerated:q1 # seeded\n", encoding="utf-8")
    skips = load_skip_list(p)
    assert skips["tests/x.test:3"] == "reason here"
    assert skips["generated:q1"] == "seeded"
    assert "tests/sqllogictest/sqlite/test/index/" in load_skip_list()


def test_collect_files_finds_corpus() -> None:
    assert [p.name for p in collect_files([HERE / "corpus"])] == ["smoke.test"]


# --- generated corpus ---


def test_generated_corpus_is_deterministic_and_parseable() -> None:
    assert generated.queries() == generated.queries()
    assert generated.dataset() == generated.dataset()
    for name, sql in generated.queries():
        (rec,) = harness.slt.parse(f"query T rowsort\n{sql}\n----\n")
        assert rec.sql == " ".join(sql.split()), name


# --- running a .test file through the harness with fakes ---


def test_run_slt_file_agree_mismatch_skip(tmp_path) -> None:
    text = (
        "skipif sqlite\n"
        "\n"
        "statement ok\nCREATE TABLE t (a INTEGER)\n"
        "\n"
        "query I rowsort\nSELECT a FROM t\n----\n1\n"
        "\n"
        "query I rowsort\nSELECT a + 1 FROM t\n----\n2\n"
        "\n"
        "query I rowsort\nSELECT a + 2 FROM t\n----\n3\n"
    )
    path = write_test(tmp_path, text)
    plasma = FakePlasma(queries={
        "SELECT a FROM t": (["a"], [(1,)]),
        "SELECT a + 1 FROM t": (["a"], [(2,)]),
        "SELECT a + 2 FROM t": (["a"], [(3,)]),
    })
    reference = FakeReference(
        queries={"SELECT a FROM t": (["a"], [(1.0,)]), "SELECT a + 1 FROM t": (["a"], [(3,)])}
    )
    report = Report(engine="fake")
    run_slt_file(path, "tests/differential/x.test", reference, {}, report, plasma=plasma)
    by_sql = {r.sql: r for r in report.results}
    assert by_sql["SELECT a FROM t"].status == "agree"
    assert by_sql["SELECT a + 1 FROM t"].status == "mismatch"
    assert "unmatched plasma rows" in by_sql["SELECT a + 1 FROM t"].detail
    assert by_sql["SELECT a + 2 FROM t"].status == "mismatch"
    assert "reference-error" in by_sql["SELECT a + 2 FROM t"].detail
    assert report.mismatches and report.agreed == 2  # the statement plus one agreeing query


def test_run_slt_file_skip_list_and_conditions(tmp_path) -> None:
    text = (
        "statement ok\nCREATE TABLE t (a INTEGER)\n"
        "\n"
        "query I rowsort\nSELECT 1\n----\n1\n"
        "\n"
        "query I rowsort\nSELECT 2\n----\n2\n"
        "\n"
        "onlyif sqlite\n"
        "query I rowsort\nSELECT 3\n----\n3\n"
    )
    path = write_test(tmp_path, text)
    plasma = FakePlasma(queries={"SELECT 1": (["a"], [(1,)]), "SELECT 2": (["a"], [(2,)])})
    reference = FakeReference(queries={"SELECT 1": (["a"], [(1,)]), "SELECT 2": (["a"], [(2,)])})
    report = Report(engine="fake")
    line = next(r.line for r in harness.slt.run_file(path) if r.sql == "SELECT 2")
    skips = {f"tests/differential/x.test:{line}": "known diff vs duckdb"}
    run_slt_file(path, "tests/differential/x.test", reference, skips, report, plasma=plasma)
    statuses = {r.sql: r.status for r in report.results}
    assert statuses["SELECT 1"] == "agree"
    assert statuses["SELECT 2"] == "skip" and "known diff" in next(r.detail for r in report.results if r.sql == "SELECT 2")
    assert statuses["SELECT 3"] == "skip"


def test_run_slt_file_statement_error_records(tmp_path) -> None:
    text = "statement error\nSELECT boom FROM t\n\nstatement ok\nSELECT boom2 FROM t\n"
    path = write_test(tmp_path, text)
    plasma = FakePlasma(statements={
        "SELECT boom FROM t": ValueError("no such column"),
        "SELECT boom2 FROM t": RuntimeError("unsupported"),
    })
    reference = FakeReference()
    report = Report(engine="fake")
    run_slt_file(path, "x.test", reference, {}, report, plasma=plasma)
    assert [r.status for r in report.results] == ["agree", "mismatch"]
    assert "statement-error" in report.results[1].detail


def test_print_report_exit_code_and_output(tmp_path, capsys) -> None:
    report = Report(engine="fake", engine_version="0", results=[
        CaseResult("a.test:1", "query", "SELECT 1", "agree"),
        CaseResult(
            "a.test:2", "query", "SELECT 2", "mismatch", "result: row count differs: 1 vs 2",
            plasma_rows=[wire.encode_row((2,))], reference_rows=[wire.encode_row((3,))],
        ),
        CaseResult("a.test:3", "query", "SELECT 3", "skip", "known"),
    ])
    assert print_report(report) == 1
    out = capsys.readouterr().out
    assert "MISMATCH a.test:2" in out and "plasma: 1 rows" in out and "reference: 1 rows" in out
    assert "1 mismatch" in out
    report.results = [r for r in report.results if r.status != "mismatch"]
    assert print_report(report) == 0
