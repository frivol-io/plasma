"""Smoke test for the out-of-core suite in bench/outofcore.

It makes a small data set, runs the join and group-by workloads under a memory limit that is far below
the size of the data, and checks that they give the right answer, spill, and are recorded as JSON under
bench/results/outofcore. Run it with:

    uv run --no-sync pytest tests/bench/test_outofcore.py -q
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
def test_outofcore_suite_spills_under_a_small_limit_and_records_json() -> None:
    done = run(
        "bench/outofcore/run.py",
        "--rows", "100000",
        "--items", "1000",
        "--parts", "16",
        "--runs", "1",
        "--queries", "3,5",
        "--memory-limit", "512KiB",
        "--morsel-rows", "8192",
        "--build", "debug",
    )
    out = done.stdout
    assert done.returncode == 0, done.stderr + out
    assert "| 3 | Hash join events with items | ok |" in out, out
    assert "| 5 | Group by user, many groups | ok |" in out, out
    assert "2 of 2 workloads gave the right answer." in out, out
    assert "Memory limit: 512KiB" in out, out
    records = sorted((ROOT / "bench" / "results" / "outofcore").glob("outofcore-*.json"))
    assert records, "the runner saves its record under bench/results/outofcore"
    record = json.loads(records[-1].read_text())
    assert record["suite"] == "outofcore"
    assert record["memory_limit"] == "512KiB"
    assert record["runs"] == 1 and record["warmup"] == 1
    assert record["peak_rss_bytes"] > 0
    assert record["data"]["rows"] == 100000
    by_query = {q["query"]: q for q in record["queries"]}
    assert set(by_query) == {3, 5}
    for query in by_query.values():
        assert query["result"] == "ok"
        assert query["median_ns"] > 0
    assert by_query[5]["spilled_max_bytes"] > 0, "the many-group group-by spilled under the small memory limit"
