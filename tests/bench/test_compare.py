"""Smoke test for the comparison runner in bench/compare.

It runs the runner on a tiny TPC-H data set (scale factor 0.01, made by the same prepare script
the Plasma runs use) and checks that it produces a comparison table for both engines.
"""

import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]


def run(*command: str) -> subprocess.CompletedProcess:
    return subprocess.run(list(command), cwd=ROOT, capture_output=True, text=True)


def test_comparison_runner_produces_a_table() -> None:
    prepared = run("uv", "run", "--script", "bench/tpch/prepare.py", "--scale", "0.01")
    assert prepared.returncode == 0, prepared.stderr
    done = run(
        "uv",
        "run",
        "--script",
        "bench/compare/run.py",
        "--suite",
        "tpch",
        "--scale",
        "0.01",
        "--queries",
        "1,6",
        "--runs",
        "1",
        "--engines",
        "duckdb,polars",
    )
    out = done.stdout
    assert done.returncode == 0, done.stderr + out
    assert "| Query | duckdb " in out and "| polars " in out, out
    assert "| 1 |" in out and "| 6 |" in out, out
    assert "gave the right answer" in out, out
    saved = list((ROOT / "bench" / "results" / "tpch").glob("compare-*.md"))
    assert saved, "the runner saves its tables under bench/results"
