"""Interop between Plasma's Substrait codec and the official ``substrait`` Python library.

Two directions are checked here:

- Export: every golden file under ``tests/golden/substrait`` is a hex-encoded Substrait
  ``Plan`` produced by ``plasma.substrait.to_substrait`` (see ``pkg/planner/substrait``);
  the official library must parse it as a one-relation plan at version 0.37.
- Import: the ``.pb`` files under ``fixtures/import`` are written by the official library
  (regenerate with ``uv run --no-project --with substrait python tests/substrait/make_fixtures.py``)
  and must parse with it; the Blood side of that direction is the test
  "a plan written by the substrait python library imports into a Plasma plan" in
  ``pkg/planner/substrait/substrait_tests.blood``, re-run here through the ``blood`` CLI.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest

substrait = pytest.importorskip("substrait", reason="run with substrait installed, e.g. uv sync")
from substrait import plan_pb2  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
GOLDEN = REPO_ROOT / "tests" / "golden" / "substrait"
FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "import"

EXPECTED_MAJOR = 0
EXPECTED_MINOR = 37


def _parse_plan(data: bytes) -> plan_pb2.Plan:
    plan = plan_pb2.Plan()
    plan.ParseFromString(data)
    return plan


def test_golden_exports_parse_with_the_official_library():
    """Every golden export parses as a Substrait 0.37 plan with exactly one relation."""
    golden_files = sorted(GOLDEN.glob("*.txt"))
    assert len(golden_files) >= 8
    for path in golden_files:
        plan = _parse_plan(bytes.fromhex(path.read_text().strip()))
        assert (plan.version.major_number, plan.version.minor_number) == (EXPECTED_MAJOR, EXPECTED_MINOR), path.name
        assert len(plan.relations) == 1, path.name
        assert plan.relations[0].HasField("root"), path.name
        assert plan.relations[0].root.HasField("input"), path.name


def test_library_written_fixtures_parse_with_the_official_library():
    """The import fixtures are valid plans for the library that wrote them."""
    fixtures = sorted(FIXTURES.glob("*.pb"))
    assert fixtures, "run tests/substrait/make_fixtures.py first"
    for path in fixtures:
        plan = _parse_plan(path.read_bytes())
        assert (plan.version.major_number, plan.version.minor_number) == (EXPECTED_MAJOR, EXPECTED_MINOR), path.name
        assert len(plan.relations) == 1, path.name


def test_blood_imports_the_library_written_fixture():
    """The Blood importer reads what the official library wrote (fixture round-trip)."""
    blood = shutil.which("blood")
    if blood is None:
        pytest.skip("blood is not on PATH")
    result = subprocess.run(
        [blood, "test", "pkg/planner/substrait", "-k", "python library"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "failed=0" in result.stdout
