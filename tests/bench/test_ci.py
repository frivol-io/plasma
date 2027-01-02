"""Tests for bench/tpch/ci.py, which compares a CI TPC-H run with the base branch (same-runner run or committed baseline).

Run them with: uv run --no-sync pytest tests/bench/test_ci.py -q
"""

import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]

spec = importlib.util.spec_from_file_location("ci", ROOT / "bench" / "tpch" / "ci.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)

RUN = """- Date: 2027-01-02
- Machine: Example CPU, 4 cores, 16 GiB memory
- OS: Linux-6.8.0-x86_64-with-glibc2.39
- Plasma: 0123456789abcdef0123456789abcdef01234567
- Compiler: blood 0.0.30 (#76630ce8), --release --lto full
- Data: TPC-H scale factor 1, parquet
- Runs: median of 5 after one warm-up, workers: one per core
- Tables: read from their files in every run

The 8 tables stay in parquet files; each run reads them.

| Query | Result | Median (ms) | Fastest (ms) | Slowest (ms) | Rows |
|---|---|---|---|---|---|
| 1 | ok | 600.0 | 590.0 | 610.0 | 4 |
| 6 | ok | 200.0 | 190.0 | 210.0 | 1 |
| 21 | ok | 400.0 | 395.0 | 405.0 | 100 |

3 of 3 queries gave the right answer.
"""

RUN_WRONG = RUN.replace("| 21 | ok | 400.0 | 395.0 | 405.0 | 100 |", "| 21 | WRONG | | | | |").replace(
    "3 of 3 queries gave the right answer.", "2 of 3 queries gave the right answer."
)

BASELINE = """- Date: 2027-01-01
- Machine: Apple M4, 10 cores, 16 GiB memory
- OS: macOS-15.7.3-arm64-arm-64bit
- Plasma: fedcba9876543210fedcba9876543210fedcba98
- Compiler: blood 0.0.29 (#c8e66b85), --release --lto full
- Data: TPC-H scale factor 1, parquet
- Runs: median of 3 after one warm-up, workers: one per core
- Tables: read from their files in every run

| Query | Result | Median (ms) | Fastest (ms) | Slowest (ms) | Rows |
|---|---|---|---|---|---|
| 1 | ok | 590.0 | 580.0 | 600.0 | 4 |
| 6 | ok | 210.0 | 200.0 | 220.0 | 1 |
| 21 | ok | 390.0 | 385.0 | 395.0 | 100 |

3 of 3 queries gave the right answer.
"""

BASELINE_SLOW = BASELINE.replace("590.0 | 580.0 | 600.0", "300.0 | 290.0 | 310.0").replace(
    "210.0 | 200.0 | 220.0", "100.0 | 95.0 | 105.0"
).replace("390.0 | 385.0 | 395.0", "200.0 | 195.0 | 205.0")


def write(tmp_path: pathlib.Path, name: str, text: str) -> pathlib.Path:
    path = tmp_path / name
    path.write_text(text)
    return path


def run_ci(tmp_path: pathlib.Path, run_md: str, baseline_md: str | None, *extra: str) -> tuple[int, pathlib.Path, pathlib.Path]:
    run = write(tmp_path, "run.md", run_md)
    baseline_dir = tmp_path / "baseline"
    baseline_dir.mkdir(exist_ok=True)
    if baseline_md is not None:
        write(baseline_dir, "plasma-sf1-2027-01-01-000000.md", baseline_md)
    saved = tmp_path / "record.json"
    comment = tmp_path / "comment.md"
    code = ci.main(
        [
            "--run",
            str(run),
            "--baseline-dir",
            str(baseline_dir),
            "--scale",
            "1",
            "--json",
            str(saved),
            "--comment",
            str(comment),
            *extra,
        ]
    )
    return code, saved, comment


def test_baseline_files_pick_the_newest_md_and_json(tmp_path: pathlib.Path) -> None:
    folder = tmp_path / "tpch"
    folder.mkdir()
    write(folder, "plasma-sf1-2027-01-01-000000.md", BASELINE)
    write(folder, "plasma-sf1-2027-02-01-000000.json", "{}")
    write(folder, "plasma-sf10-2027-02-01-000000.md", BASELINE)
    write(folder, "ci-sf1-run.md", RUN)  # a run output in the same folder is not a baseline
    found = ci.baseline_files(folder, "1")
    assert [path.name for path in found] == ["plasma-sf1-2027-01-01-000000.md", "plasma-sf1-2027-02-01-000000.json"]


def test_compare_gives_per_query_ratios_and_totals() -> None:
    parsed = ci.render.parse_plasma_run(RUN)
    baseline = {
        "queries": {
            1: {"result": "ok", "median_ns": 590_000_000},
            6: {"result": "ok", "median_ns": 210_000_000},
            21: {"result": "ok", "median_ns": 390_000_000},
        }
    }
    rows, totals = ci.compare(parsed, baseline)
    assert [(r["query"], r["median_ms"], r["base_median_ms"], r["ratio"]) for r in rows] == [
        (1, 600.0, 590.0, 1.017),
        (6, 200.0, 210.0, 0.952),
        (21, 400.0, 390.0, 1.026),
    ]
    assert totals == {"median_ms": 1200.0, "base_median_ms": 1190.0, "ratio": 1.008, "delta_pct": 0.8, "ok": 3, "of": 3}


def test_main_passes_the_gate_and_writes_record_and_comment(tmp_path: pathlib.Path) -> None:
    code, saved, comment = run_ci(tmp_path, RUN, BASELINE, "--gate", "1.05")
    assert code == 0
    record = json.loads(saved.read_text())
    assert record["scale"] == "1" and record["totals"]["ratio"] == 1.008
    assert record["baseline"]["file"] == "plasma-sf1-2027-01-01-000000.md"
    assert record["baseline"]["totals"]["gate"] == "PASS (1.008x <= 1.05x)"
    assert [q["query"] for q in record["queries"]] == [1, 6, 21]
    text = comment.read_text()
    assert "### TPC-H SF1 in CI" in text
    assert "| 1 | 590.0 | 600.0 | +1.7% | 1.02 | 4 |" in text
    assert "| **total** | **1190.0** | **1200.0** | **+0.8%** | **1.01** | |" in text
    assert "**Gate**" in text and "PASS" in text
    assert "Apple M4, 10 cores" in text  # the baseline's machine is recorded next to the numbers


def test_main_fails_the_gate_above_the_threshold(tmp_path: pathlib.Path) -> None:
    code, saved, _ = run_ci(tmp_path, RUN, BASELINE_SLOW, "--gate", "1.05")
    assert code == 3
    record = json.loads(saved.read_text())
    assert record["totals"]["ratio"] == 2.0
    assert record["baseline"]["totals"]["gate"].startswith("FAIL")


def test_main_fails_the_gate_on_a_wrong_answer(tmp_path: pathlib.Path) -> None:
    code, saved, comment = run_ci(tmp_path, RUN_WRONG, BASELINE, "--gate", "1.05")
    assert code == 3
    assert "2 of 3 queries gave the right answer" in comment.read_text()
    assert json.loads(saved.read_text())["totals"]["ok"] == 2


def test_main_fails_the_gate_without_a_baseline(tmp_path: pathlib.Path) -> None:
    code, saved, comment = run_ci(tmp_path, RUN, None, "--gate", "1.05")
    assert code == 3
    assert json.loads(saved.read_text())["baseline"] == {"file": None, "note": "no committed baseline found"}
    assert "none found, no gate" in comment.read_text()


def test_main_compares_against_a_same_runner_baseline_run(tmp_path: pathlib.Path) -> None:
    """--baseline-run compares with a run of the base branch on the same runner, not a committed file."""
    run = write(tmp_path, "run.md", RUN)
    base_run = write(tmp_path, "base-run.md", BASELINE)
    saved = tmp_path / "record.json"
    comment = tmp_path / "comment.md"
    code = ci.main(
        [
            "--run", str(run),
            "--baseline-run", str(base_run),
            "--scale", "1",
            "--json", str(saved),
            "--comment", str(comment),
            "--gate", "1.05",
        ]
    )
    assert code == 0
    record = json.loads(saved.read_text())
    assert record["totals"]["ratio"] == 1.008
    assert record["baseline"]["file"] == "base-run.md"
    text = comment.read_text()
    assert "same runner" in text
    assert "| 1 | 590.0 | 600.0 | +1.7% | 1.02 | 4 |" in text
    assert "**Gate**" in text and "PASS" in text


def test_main_gates_against_a_same_runner_baseline_run(tmp_path: pathlib.Path) -> None:
    run = write(tmp_path, "run.md", RUN)
    base_run = write(tmp_path, "base-run.md", BASELINE_SLOW)
    code = ci.main(
        [
            "--run", str(run),
            "--baseline-run", str(base_run),
            "--scale", "1",
            "--json", str(tmp_path / "record.json"),
            "--gate", "1.05",
        ]
    )
    assert code == 3


def test_a_saved_json_record_is_a_baseline_too(tmp_path: pathlib.Path) -> None:
    code, saved, _ = run_ci(tmp_path, RUN, BASELINE, "--gate", "1.05")
    assert code == 0
    # The record this script writes is named like a baseline, so a maintainer can commit it as one.
    folder = tmp_path / "records"
    folder.mkdir()
    record = json.loads(saved.read_text())
    (folder / "plasma-sf1-2027-03-01-000000.json").write_text(json.dumps(record))
    run = write(tmp_path, "run2.md", RUN)
    code = ci.main(
        [
            "--run", str(run),
            "--baseline-dir", str(folder),
            "--json", str(tmp_path / "again.json"),
            "--gate", "1.05",
        ]
    )
    assert code == 0
    again = json.loads((tmp_path / "again.json").read_text())
    assert again["baseline"]["file"] == "plasma-sf1-2027-03-01-000000.json"
    assert again["baseline"]["totals"]["ratio"] == 1.0
