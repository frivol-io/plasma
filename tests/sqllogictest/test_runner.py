"""Unit tests for the sqllogictest runner, with a fake session (no engine needed)."""

import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from runner import (  # noqa: E402
    FileReport,
    Outcome,
    PlasmaSession,
    Unsupported,
    compare_query,
    execute_records,
    format_value,
    load_skip_list,
    parse,
    print_report,
    run_file,
    run_files,
    skip_reason_for,
    sort_values,
    type_token,
)


class FakeSession:
    """A session that answers from dicts: sql -> rows for queries, sql -> error for statements."""

    name = "plasma"

    def __init__(self, queries=None, statements=None):
        self.queries = queries or {}
        self.statements = statements or {}
        self.calls: list[tuple[str, str]] = []

    def execute_statement(self, sql):
        self.calls.append(("statement", sql))
        if sql in self.statements:
            error = self.statements[sql]
            if error is not None:
                raise error
            return
        raise AssertionError(f"unexpected statement: {sql}")

    def execute_query(self, sql):
        self.calls.append(("query", sql))
        if sql in self.queries:
            result = self.queries[sql]
            if isinstance(result, Exception):
                raise result
            return result
        raise AssertionError(f"unexpected query: {sql}")


def run(text, session):
    return execute_records(parse(text), session, "<test>")


# --- parsing ---


def test_parse_control_records() -> None:
    records = parse("skipif mysql\nonlyif plasma\nhash-threshold 8\nhalt\nstatement ok\nSELECT 1\n")
    assert [r.kind for r in records] == ["skipif", "onlyif", "hash-threshold", "halt", "statement"]
    assert records[0].condition == "mysql"
    assert records[2].value == 8


def test_parse_query_hash_label_and_crlf() -> None:
    (rec,) = parse("query I rowsort x0\r\nSELECT 1\r\n----\r\n1\r\n")
    assert rec.label == "x0"
    assert rec.sql == "SELECT 1"
    assert rec.expected == ["1"]


def test_parse_query_error() -> None:
    (rec,) = parse("query error\nSELECT boom\n")
    assert rec.expect_error


def test_parse_type_words_and_blob() -> None:
    (rec,) = parse("query integer text rowsort\nSELECT 1, 'a'\n----\n1\na\n")
    assert rec.types == "IT"
    assert rec.sort == "rowsort"
    (rec,) = parse("query blob\nSELECT x'00ff'\n----\nX'00FF'\n")
    assert rec.types == "B"
    assert rec.sort == "nosort"
    assert type_token("Real") == "R"
    assert type_token("x0") is None
    with pytest.raises(Exception):
        parse("query integer x0\nSELECT 1\n----\n1\n")


# --- formatting and comparison ---


def test_format_value_sqlite_profile() -> None:
    assert format_value(None, "I") == "NULL"
    assert format_value(3.14159, "R") == "3.142"
    assert format_value(2.0, "T") == "2.0"
    assert format_value("", "T") == "(empty)"
    assert format_value("a\nb", "T") == "a@b"
    assert format_value(2**31 + 5, "I") == "-2147483643"  # 32-bit truncation like the harness


def test_format_value_plasma_profile() -> None:
    assert format_value(2**40, "I", "plasma") == str(2**40)
    assert format_value(1.0, "R", "plasma") == "1.0"
    assert format_value(1.5, "R", "plasma") == "1.5"


def test_format_value_blob() -> None:
    assert format_value(bytes.fromhex("dead"), "B") == "X'DEAD'"
    assert format_value(None, "B") == "NULL"
    assert sort_values([(bytes.fromhex("01"),)], "B", "nosort") == ["X'01'"]


def test_sort_values_modes() -> None:
    rows = [(2, "b"), (1, "a")]
    assert sort_values(rows, "IT", "nosort") == ["2", "b", "1", "a"]
    assert sort_values(rows, "IT", "rowsort") == ["1", "a", "2", "b"]
    assert sort_values(rows, "IT", "valuesort") == ["1", "2", "a", "b"]


def test_compare_query_hash_line() -> None:
    from runner import result_hash

    line = result_hash(["1", "a"])
    (rec,) = parse(f"query IT nosort\nSELECT 1, 'a'\n----\n{line}\n")
    assert compare_query([(1, "a")], rec, {}) is None
    assert compare_query([(1, "b")], rec, {}) is not None
    assert compare_query([(1, "a"), (2, "b")], rec, {}) is not None


def test_compare_query_label_reuse() -> None:
    first = parse("query I nosort x0\nSELECT 1\n----\n1\n")[0]
    again = parse("query I nosort x0\nSELECT 1\n----\n")[0]
    other = parse("query I nosort x0\nSELECT 2\n----\n")[0]
    labels: dict[str, str] = {}
    assert compare_query([(1,)], first, labels) is None
    assert compare_query([(1,)], again, labels) is None
    assert compare_query([(2,)], other, labels) is not None


def test_compare_query_wrong_column_count() -> None:
    (rec,) = parse("query II nosort\nSELECT 1\n----\n1\n2\n")
    detail = compare_query([(1,)], rec, {})
    assert detail and "result columns" in detail


# --- executing records ---


def test_statement_ok_and_error() -> None:
    session = FakeSession(statements={"SELECT 1": None, "SELECT boom": ValueError("bad")})
    report = run("statement ok\nSELECT 1\n\nstatement error\nSELECT boom\n", session)
    assert [o.status for o in report.outcomes] == ["pass", "pass"]
    report = run("statement ok\nSELECT boom\n\nstatement error\nSELECT 1\n", session)
    assert [o.status for o in report.outcomes] == ["fail", "fail"]


def test_query_pass_and_fail_reports_results() -> None:
    session = FakeSession(queries={"SELECT a FROM t": [(2,), (1,)]})
    report = run("query I rowsort\nSELECT a FROM t\n----\n1\n2\n", session)
    assert report.outcomes[0].status == "pass"
    report = run("query I rowsort\nSELECT a FROM t\n----\n1\n3\n", session)
    outcome = report.outcomes[0]
    assert outcome.status == "fail"
    assert "expected [3], got [2]" in outcome.detail
    assert outcome.sql == "SELECT a FROM t"


def test_query_error_record() -> None:
    session = FakeSession(queries={"SELECT boom": ValueError("bad"), "SELECT 1": [(1,)]})
    report = run("query error\nSELECT boom\n\nquery error\nSELECT 1\n", session)
    assert [o.status for o in report.outcomes] == ["pass", "fail"]


def test_skipif_onlyif_against_engine_name() -> None:
    session = FakeSession(statements={"SELECT 1": None})
    text = (
        "onlyif sqlite\nstatement ok\nSELECT 1\n\n"  # sqlite-only: skipped for plasma
        "skipif sqlite\nstatement ok\nSELECT 1\n\n"  # runs for plasma
        "onlyif plasma\nstatement ok\nSELECT 1\n\n"  # runs
        "skipif plasma\nstatement ok\nSELECT 1\n\n"  # skipped
        "skipif !sqlite\nstatement ok\nSELECT 1\n"  # skipped: plasma is not sqlite
    )
    report = run(text, session)
    assert [o.status for o in report.outcomes] == ["skip", "pass", "pass", "skip", "skip"]
    assert len(session.calls) == 2


def test_halt_stops_the_file() -> None:
    session = FakeSession(statements={"SELECT 1": None})
    report = run("statement ok\nSELECT 1\n\nhalt\n\nstatement ok\nSELECT 1\n", session)
    assert [o.status for o in report.outcomes] == ["pass", "skip", "skip"]
    assert len(session.calls) == 1


def test_unsupported_statement_fails_but_counts_as_error_when_expected() -> None:
    class NoDDL(FakeSession):
        def execute_statement(self, sql):
            raise Unsupported("PRAGMA needs a catalog")

    report = run("statement ok\nPRAGMA x\n\nstatement error\nPRAGMA x\n", NoDDL())
    assert [o.status for o in report.outcomes] == ["fail", "pass"]
    assert "unsupported" in report.outcomes[0].detail


def test_run_files_honors_skip_list(tmp_path: Path) -> None:
    (tmp_path / "a.test").write_text("statement ok\nSELECT 1\n")
    (tmp_path / "b.test").write_text("statement ok\nSELECT 1\n")
    skips = {"b.test": "needs triggers"}
    assert skip_reason_for("b.test", skips) == "needs triggers"
    assert skip_reason_for("dir/x.test", {"dir/": "bulk"}) == "bulk"
    session = FakeSession(statements={"SELECT 1": None})
    reports = run_files(
        sorted(tmp_path.glob("*.test")), session_factory=lambda: session, root=tmp_path, skip_list=skips
    )
    assert [r.path for r in reports] == ["a.test", "b.test"]
    assert reports[1].skip_reason == "needs triggers"
    assert reports[0].passed == 1 and len(session.calls) == 1


def test_load_skip_list(tmp_path: Path) -> None:
    p = tmp_path / "skip.list"
    p.write_text("# comment\n\nsqlite/test/x.test # reason here\nsqlite/test/index/\n")
    assert load_skip_list(p) == {"sqlite/test/x.test": "reason here", "sqlite/test/index/": ""}


# --- reporting ---


def _report_with_outcomes() -> FileReport:
    return FileReport(
        "smoke/basic.test",
        outcomes=[
            Outcome(10, "statement", "pass", sql="CREATE TABLE t (a INTEGER)"),
            Outcome(20, "query", "fail", "wrong result value 0: expected [3], got [2]", "SELECT a FROM t"),
            Outcome(30, "query", "skip", "skipif condition", "SELECT b FROM t"),
        ],
    )


def test_print_report_failure_shows_file_line_sql_expected_actual() -> None:
    out = io.StringIO()
    code = print_report([_report_with_outcomes()], out=out)
    text = out.getvalue()
    assert code == 1
    assert "FAIL smoke/basic.test:20 query:" in text
    assert "expected [3], got [2]" in text
    assert "[sql: SELECT a FROM t]" in text
    assert "1 fail" in text
    assert "failures: 1" in text
    assert "PASS" not in text


def test_print_report_verbose_lists_every_record_and_green_code() -> None:
    green = FileReport("a.test", outcomes=[Outcome(1, "statement", "pass"), Outcome(2, "query", "skip", "onlyif condition")])
    out = io.StringIO()
    code = print_report([green, _report_with_outcomes()], out=out, verbose=True)
    text = out.getvalue()
    assert code == 1
    assert "PASS a.test:1 statement" in text
    assert "SKIP a.test:2 query" in text
    assert "FAIL smoke/basic.test:20 query:" in text
    out = io.StringIO()
    assert print_report([green], out=out, verbose=True) == 0
    assert "failures: 0" in out.getvalue()


# --- the Plasma session's catalog emulation (queries faked) ---


def fake_plasma_session(monkeypatch, answers: dict[str, list[tuple]]) -> PlasmaSession:
    session = PlasmaSession()

    def fake_query(sql):
        return answers[sql]

    monkeypatch.setattr(session, "execute_query", fake_query)
    return session


def test_create_insert_drop_table(monkeypatch) -> None:
    session = fake_plasma_session(
        monkeypatch,
        {"SELECT 1, 'x'": [(1, "x")], "SELECT 'y', 2": [("y", 2)]},
    )
    session.execute_statement("CREATE TABLE t (a INTEGER, b VARCHAR)")
    session.execute_statement("INSERT INTO t VALUES (1, 'x')")
    session.execute_statement("INSERT INTO t (b, a) VALUES ('y', 2)")
    assert session.tables["t"].to_pydict() == {"a": [1, 2], "b": ["x", "y"]}
    session.execute_statement("DROP TABLE t")
    assert "t" not in session.tables
    with pytest.raises(ValueError, match="no such table"):
        session.execute_statement("DROP TABLE t")


def test_insert_into_missing_table_errors(monkeypatch) -> None:
    session = fake_plasma_session(monkeypatch, {})
    with pytest.raises(ValueError, match="no such table"):
        session.execute_statement("INSERT INTO nope VALUES (1)")


def test_update_and_delete_are_rewritten(monkeypatch) -> None:
    answers = {
        "SELECT 1": [(1,)],
        'SELECT CASE WHEN (a > 1) THEN (a * 10) ELSE "a" END AS "a" FROM "t"': [(10,), (2,)],
        'SELECT * FROM "t" WHERE NOT (a > 1)': [(1,)],
    }
    session = fake_plasma_session(monkeypatch, answers)
    session.execute_statement("CREATE TABLE t (a INTEGER)")
    session.execute_statement("INSERT INTO t VALUES (1)")
    session.execute_statement("UPDATE t SET a = a * 10 WHERE a > 1")
    assert session.tables["t"].to_pydict() == {"a": [10, 2]}
    session.execute_statement("DELETE FROM t WHERE a > 1")
    assert session.tables["t"].to_pydict() == {"a": [1]}


def test_create_view_expands_in_queries(monkeypatch) -> None:
    session = fake_plasma_session(monkeypatch, {})
    session.execute_statement("CREATE TABLE t (a INTEGER)")
    session.execute_statement("CREATE VIEW v AS SELECT a FROM t WHERE a > 0")
    seen = []

    def spy(sql):
        seen.append(sql)
        return []

    monkeypatch.setattr(session, "execute_query", spy)
    expanded = session._expand_views("SELECT * FROM v JOIN t ON t.a = v.a")
    assert expanded == (
        'SELECT * FROM (SELECT a FROM t WHERE a > 0) AS "v" '
        "JOIN t ON t.a = (SELECT a FROM t WHERE a > 0).a"
    )


def test_triggers_are_unsupported(monkeypatch) -> None:
    session = fake_plasma_session(monkeypatch, {})
    with pytest.raises(Unsupported):
        session.execute_statement("CREATE TRIGGER tr AFTER INSERT ON t BEGIN SELECT 1; END")
