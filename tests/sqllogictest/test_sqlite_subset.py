"""Run a small subset of the vendored SQLite sqllogictest suite against Plasma, green.

The full suite runs with ``uv run python tests/sqllogictest/runner.py`` (see
``sqlite/README.md`` for the pass rate per directory); this test keeps a fast,
fully green slice in CI: every record of these vendored files passes, plus the
first records of ``select2.test`` (which is 100% green end to end).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402

from runner import PlasmaSession, execute_records, run_file, run_files  # noqa: E402

HERE = Path(__file__).parent

GREEN_FILES = [
    "sqlite/test/evidence/slt_lang_aggfunc.test",
    "sqlite/test/evidence/slt_lang_createtrigger.test",
    "sqlite/test/evidence/slt_lang_createview.test",
    "sqlite/test/evidence/slt_lang_dropindex.test",
    "sqlite/test/evidence/slt_lang_droptable.test",
    "sqlite/test/evidence/slt_lang_droptrigger.test",
    "sqlite/test/evidence/slt_lang_dropview.test",
    "sqlite/test/evidence/slt_lang_reindex.test",
    "sqlite/test/evidence/slt_lang_replace.test",
    "sqlite/test/evidence/slt_lang_update.test",
]

SELECT2_PREFIX = 80


@pytest.mark.parametrize("rel", GREEN_FILES)
def test_vendored_file_is_green(rel: str) -> None:
    (report,) = run_files([HERE / rel], root=HERE)
    assert report.skip_reason == ""
    assert report.total > 0
    assert report.failed == 0, f"{rel}: {[(o.line, o.detail) for o in report.outcomes if o.status == 'fail']}"


def test_select2_prefix_is_green() -> None:
    records = run_file(HERE / "sqlite/test/select2.test")[:SELECT2_PREFIX]
    report = execute_records(records, PlasmaSession(), "sqlite/test/select2.test", "sqlite")
    assert report.failed == 0
    assert report.passed > 0
