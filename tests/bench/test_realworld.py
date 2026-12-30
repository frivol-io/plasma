"""Smoke test for the real-world suite runner in bench/realworld.

It makes the small example bundle (a TPC-DS-style star schema with DuckDB-computed answers), runs two
of its queries and checks that they give the right answer and are recorded as JSON under
bench/results/realworld. Run it with:

    uv run --no-sync pytest tests/bench/test_realworld.py -q
"""

import json
import os
import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def run(*command: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PLASMA_")}
    return subprocess.run(list(command), cwd=ROOT, capture_output=True, text=True, env=env)


@pytest.mark.own_memory_limit
def test_realworld_bundle_runs_its_queries_and_records_json() -> None:
    done = run("bench/realworld/run.py", "--rows", "20000", "--runs", "1", "--queries", "1,3", "--build", "debug")
    out = done.stdout
    assert done.returncode == 0, done.stderr + out
    assert "| 1 | ok |" in out, out
    assert "| 3 | ok |" in out, out
    assert "2 of 2 queries ran, 2 with the right answer." in out, out
    records = sorted((ROOT / "bench" / "results" / "realworld").glob("realworld-*.json"))
    assert records, "the runner saves its record under bench/results/realworld"
    record = json.loads(records[-1].read_text())
    assert record["suite"] == "realworld"
    assert record["peak_rss_bytes"] > 0
    by_query = {q["query"]: q for q in record["queries"]}
    assert set(by_query) == {1, 3}
    for query in by_query.values():
        assert query["result"] == "ok"
        assert query["median_ns"] > 0
        assert query["rows"] > 0
