"""CI smoke for the differential harness: a small corpus against the reference engine.

Runs in well under a minute: the corpus in ``corpus/`` plus the first generated queries.
Skips when the reference engine is unavailable — neither importable in this environment
nor fetchable with ``uv run --with duckdb`` (for example offline). The full corpus runs with
``uv run python tests/differential/harness.py``; see docs/internals/differential-testing.md.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402

import harness  # noqa: E402
import wire  # noqa: E402

HERE = Path(__file__).parent
SPAWN_TIMEOUT = 45.0
GENERATED_LIMIT = 8


@pytest.fixture(scope="module")
def reference():
    if not harness.engine_available("duckdb", spawn_timeout=SPAWN_TIMEOUT):
        pytest.skip("duckdb is unavailable: not importable and `uv run --with duckdb` did not answer in time")
    session = harness.ReferenceSession("duckdb")
    yield session
    session.close()


def test_reference_worker_answers_queries(reference) -> None:
    columns, rows, err = reference.query("SELECT 1 AS one, 'x' AS s, NULL AS n")
    assert err is None
    assert columns == ["one", "s", "n"]
    assert rows == [wire.encode_row((1, "x", None))]
    _, _, err = reference.query("SELECT no_such_column FROM no_such_table")
    assert err is not None


def test_smoke_corpus_matches_reference(reference) -> None:
    start = time.monotonic()
    report = harness.run_all([HERE / "corpus"], generated_limit=GENERATED_LIMIT, reference=reference)
    elapsed = time.monotonic() - start
    assert elapsed < 60, f"smoke subset took {elapsed:.1f}s"
    assert report.agreed > 0
    assert report.engine == "duckdb" and report.engine_version
    mismatches = [(r.source, r.detail) for r in report.mismatches]
    assert mismatches == [], f"differential mismatches: {mismatches}"
