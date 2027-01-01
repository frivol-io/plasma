"""Unit tests for the differential issue filer (fake gh, no network, no reference engine)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402

import file_issues  # noqa: E402
from file_issues import (  # noqa: E402
    find_open_issue,
    issue_body,
    issue_title,
    load_skips,
    new_mismatches,
    skip_reason,
)

HERE = Path(__file__).parent


def make_mismatch(source="tests/x.test:3", kind="query", minimized="SELECT 1"):
    return {
        "source": source,
        "kind": kind,
        "sql": "SELECT a, b FROM t ORDER BY a FETCH FIRST ROWS WITH TIES",
        "detail": "result: unmatched plasma rows: (1,)",
        "minimized": minimized,
        "plasma": {"error": None, "columns": ["a", "b"], "rows": [[["int", "1"], ["str", "x"]]]},
        "reference": {"error": None, "columns": ["a", "b"], "rows": [[["int", "1"]]]},
    }


def make_report(mismatches):
    return {
        "engine": "duckdb",
        "engine_version": "2.0.1",
        "counts": {"total": 10, "agree": 8, "mismatch": len(mismatches), "skip": 2},
        "mismatches": mismatches,
    }


class FakeGh:
    """Records gh calls; answers `issue list` with a canned open-issue list."""

    def __init__(self, open_issues=None):
        self.calls = []
        self.open_issues = open_issues or []

    def __call__(self, args):
        self.calls.append(args)
        if args[:2] == ["issue", "list"]:
            return json.dumps(self.open_issues)
        return ""

    @property
    def creates(self):
        return [c for c in self.calls if c[:2] == ["issue", "create"]]

    @property
    def comments(self):
        return [c for c in self.calls if c[:2] == ["issue", "comment"]]


def test_skip_reason_forms():
    skips = {"tests/a/b.test:12": "known", "tests/a/": "dir", "generated:q": "seeded"}
    assert skip_reason("tests/a/b.test:12", skips) == "known"
    assert skip_reason("tests/a/c.test:3", skips) == "dir"
    assert skip_reason("generated:q", skips) == "seeded"
    assert skip_reason("tests/b/x.test:1", skips) is None


def test_load_skips(tmp_path):
    p = tmp_path / "skip.list"
    p.write_text("# header\ntests/x.test:1 # known\n\ngenerated:q # seeded\n")
    assert load_skips(p) == {"tests/x.test:1": "known", "generated:q": "seeded"}
    assert load_skips(tmp_path / "missing.list") == {}


def test_new_mismatches_filters_skip_list():
    skips = {"tests/known.test:7": "known difference"}
    report = make_report([make_mismatch("tests/known.test:7"), make_mismatch("tests/new.test:1")])
    todo = new_mismatches(report, skips)
    assert [m["source"] for m in todo] == ["tests/new.test:1"]


def test_issue_title():
    assert issue_title(make_mismatch()) == "[differential] tests/x.test:3 (query)"


def test_issue_body_has_minimized_repro_and_both_engines():
    body = issue_body(make_mismatch(), make_report([make_mismatch()]), run_url="https://example/run/1")
    assert "tests/x.test:3" in body
    assert "```sql\nSELECT 1\n```" in body
    assert "SELECT a, b FROM t" in body
    assert "**Plasma**" in body and "**Reference (duckdb 2.0.1)**" in body
    assert "(1, 'x')" in body  # plasma rows rendered like the harness report
    assert "https://example/run/1" in body
    assert "tests/differential/skip.list" in body


def test_issue_body_shows_errors():
    m = make_mismatch()
    m["plasma"] = {"error": "SqlError: boom", "columns": [], "rows": []}
    body = issue_body(m, make_report([m]))
    assert "ERROR SqlError: boom" in body


def test_main_files_one_issue_per_new_mismatch(tmp_path):
    report = make_report([make_mismatch("tests/new.test:1"), make_mismatch("tests/known.test:7")])
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report))
    skip_list = tmp_path / "skip.list"
    skip_list.write_text("tests/known.test:7 # known\n")
    gh = FakeGh()
    code = file_issues.main(
        [str(report_path), "--skip-list", str(skip_list), "--repo", "o/r", "--run-url", "https://run"],
        gh=gh,
    )
    assert code == 0
    assert len(gh.creates) == 1
    create = gh.creates[0]
    assert create[create.index("--repo") + 1] == "o/r"
    assert create[create.index("--title") + 1] == "[differential] tests/new.test:1 (query)"
    assert not gh.comments


def test_main_comments_instead_of_duplicating(tmp_path):
    report = make_report([make_mismatch("tests/new.test:1")])
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report))
    gh = FakeGh(open_issues=[{"number": 42, "title": "[differential] tests/new.test:1 (query)"}])
    code = file_issues.main([str(report_path), "--skip-list", str(HERE / "skip.list"), "--repo", "o/r"], gh=gh)
    assert code == 0
    assert not gh.creates
    assert len(gh.comments) == 1
    assert gh.comments[0][2] == "42"


def test_main_nothing_new_makes_no_gh_calls(tmp_path):
    report = make_report([make_mismatch("tests/known.test:7")])
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report))
    skip_list = tmp_path / "skip.list"
    skip_list.write_text("tests/known.test:7 # known\n")
    gh = FakeGh()
    code = file_issues.main([str(report_path), "--skip-list", str(skip_list), "--repo", "o/r"], gh=gh)
    assert code == 0
    assert gh.calls == []


def test_main_dry_run_prints_without_gh(tmp_path, capsys):
    report = make_report([make_mismatch()])
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report))
    gh = FakeGh()
    code = file_issues.main([str(report_path), "--skip-list", str(HERE / "skip.list"), "--dry-run"], gh=gh)
    assert code == 0
    assert gh.calls == []
    out = capsys.readouterr().out
    assert "would file: [differential] tests/x.test:3 (query)" in out
    assert "SELECT 1" in out


def test_main_requires_repo_unless_dry_run(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    report = make_report([make_mismatch()])
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report))
    with pytest.raises(SystemExit):
        file_issues.main([str(report_path), "--skip-list", str(HERE / "skip.list")], gh=FakeGh())


def test_find_open_issue():
    issues = [{"number": 7, "title": "[differential] tests/x.test:3 (query)"}]
    assert find_open_issue(issues, "tests/x.test:3") == 7
    assert find_open_issue(issues, "tests/y.test:1") is None
