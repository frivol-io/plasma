"""Smoke test for the streaming suite in bench/streaming.

It runs the TPC-H queries 1 and 6 at scale factor 0.01 under a memory limit that is far below the
size of the data, on Plasma and on both reference engines in their streaming modes, and checks
that the JSON record under bench/results/streaming has the provenance and the per-engine results.
Run it with:

    uv run --no-sync pytest tests/bench/test_streaming.py -q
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
def test_streaming_suite_runs_all_engines_under_a_small_limit_and_records_json() -> None:
    prepared = run("uv", "run", "--script", "bench/tpch/prepare.py", "--scale", "0.01")
    assert prepared.returncode == 0, prepared.stderr
    done = run(
        "bench/streaming/run.py",
        "--scale", "0.01",
        "--queries", "1,6",
        "--runs", "1",
        "--memory-limit", "16MiB",
        "--build", "debug",
    )
    out = done.stdout
    assert done.returncode == 0, done.stderr + out
    assert "| Query | plasma (ms) | duckdb (ms) | polars (ms) | Rows |" in out, out
    assert "| 1 |" in out and "| 6 |" in out, out
    assert "Memory limit: 16MiB" in out, out
    assert "plasma: 2 of 2 queries gave the right answer." in out, out
    records = sorted((ROOT / "bench" / "results" / "streaming").glob("streaming-*.json"))
    assert records, "the runner saves its record under bench/results/streaming"
    record = json.loads(records[-1].read_text())
    assert record["suite"] == "streaming"
    assert record["memory_limit"] == "16MiB"
    assert record["runs"] == 1 and record["warmup"] == 1
    assert record["data"]["scale"] == "0.01"
    assert set(record["peak_rss_bytes"]) == {"plasma", "duckdb", "polars"}
    assert all(v > 0 for v in record["peak_rss_bytes"].values())
    assert set(record["engines"]) == {"duckdb", "polars"}
    assert "memory_limit=16" in record["engines"]["duckdb"]["settings"]
    assert "ooc_memory_budget=16" in record["engines"]["polars"]["settings"]
    assert set(record["spilled_queries"]) == {"plasma", "duckdb", "polars"}
    assert all(isinstance(v, list) for v in record["spilled_queries"].values())
    by_query = {q["query"]: q for q in record["queries"]}
    assert set(by_query) == {1, 6}
    for query in by_query.values():
        for engine_name in ("plasma", "duckdb", "polars"):
            entry = query["engines"][engine_name]
            assert entry["result"] == "ok", f"query {query['query']} on {engine_name}: {entry['note']}"
            assert entry["median_ns"] is not None and entry["median_ns"] > 0
            assert isinstance(entry["spilled"], bool)
            assert "spilled_bytes" in entry
