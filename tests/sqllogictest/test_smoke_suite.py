"""The smoke suite runs end-to-end against the real engine and stays green.

``smoke/basic.test`` is the end-to-end smoke file for the M1 SQL slice: every record in it
must pass (records for not-yet-supported features carry ``skipif plasma`` and count as
skips). Run the whole directory by hand with ``just slt`` or
``uv run python tests/sqllogictest/runner.py tests/sqllogictest/smoke``.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from runner import run_files  # noqa: E402

HERE = Path(__file__).parent


def test_smoke_suite_is_green() -> None:
    reports = run_files(sorted((HERE / "smoke").rglob("*.test")), root=HERE)
    assert reports, "expected smoke .test files"
    for report in reports:
        assert report.skip_reason == ""
        assert report.passed > 0, f"{report.path}: no passing records"
        assert report.failed == 0, (
            f"{report.path}: {[(o.line, o.detail) for o in report.outcomes if o.status == 'fail']}"
        )
