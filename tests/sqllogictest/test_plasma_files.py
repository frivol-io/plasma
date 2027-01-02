"""Plasma's own ``.test`` files run against the real engine.

A new file runs without adding it here. ``FAILING`` names the files with records that do not pass yet. Take a file off the list
when all of its records pass.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from runner import run_files  # noqa: E402

HERE = Path(__file__).parent
FAILING = {
    "at_time_zone.test",
    "conditions.test",
    "copy.test",
    "create_table_as.test",
    "create_view.test",
    "date_functions.test",
    "delta.test",
    "drop_view.test",
    "insert.test",
    "intervals.test",
    "lateral.test",
    "math_functions.test",
    "recursive_queries.test",
    "set_operations.test",
    "string_functions.test",
    "window_functions.test",
}


@pytest.mark.parametrize("path", sorted([*HERE.glob("*.test"), *HERE.glob("connection/*.test")]), ids=lambda path: path.name)
def test_every_record_passes(path, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    [report] = run_files([path], root=HERE)
    failures = [(o.line, o.detail) for o in report.outcomes if o.status == "fail"]
    if path.name in FAILING:
        assert failures, f"every record of {path.name} passes now; take it off FAILING"
    else:
        assert not failures
        assert report.passed > 0
