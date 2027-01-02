#!/usr/bin/env python3
"""Run TPC-H under a memory limit too small to hold the data, on Plasma and the reference engines.

Plasma runs its own TPC-H binary with `--memory-limit`, which spills what does not fit and reports
the spilled bytes per query. DuckDB runs with `SET memory_limit` and spills to a temporary
directory; the reference streaming engine takes no memory parameter, so the runner sets its soft
out-of-core grant (POLARS_OOC_MEMORY_BUDGET_MB) to the same number of mebibytes. Every engine runs
in its own process, so the peak memory of each (`os.wait4`'s `ru_maxrss`) is recorded next to its
times, and each query records whether the engine spilled to disk, so a completed query
distinguishes streaming from spilling. The record is saved as JSON under bench/results/streaming
with the machine, OS, Plasma commit, engine versions, scale, runs and memory limit, as the bench
rules require.
"""

import argparse
import datetime
import json
import os
import pathlib
import platform
import re
import statistics
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
RESULTS = ROOT / "bench" / "results" / "streaming"
ENGINES = ("duckdb", "polars")


def output(*command: str) -> str:
    return subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def processor() -> str:
    if sys.platform == "darwin":
        return output("sysctl", "-n", "machdep.cpu.brand_string")
    for line in pathlib.Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            return line.partition(":")[2].strip()
    return platform.machine()


def machine() -> str:
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    return f"{processor()}, {os.cpu_count()} cores, {memory:.0f} GiB memory"


def milliseconds(ns: float) -> str:
    return f"{ns / 1e6:.1f}"


def mebibytes(n: int) -> str:
    return f"{n / 2**20:.1f}"


# A row of the Markdown table that bench/tpch/main.blood prints:
#   | 1 | ok | 1500.5 | 1400.2 | 1600.9 | 4 |
#   | 21 | failed | | | | |
ROW = re.compile(r"^\| (\d+) \| (\w+) \|([^|]*)\|([^|]*)\|([^|]*)\|([^|]*)\|\s*$")

# The notes bench/tpch/main.blood prints after the table, one per line:
#   - Query 5 spilled 12582912 bytes to spill files
#   - Query 21 gave a wrong answer: ...
SPILL_NOTE = re.compile(r"^- Query (\d+) spilled (\d+) bytes")
FAIL_NOTE = re.compile(r"^- Query (\d+) (?:failed|gave a wrong answer): (.*)$")


def spilled_bytes(lines: list[str]) -> dict[int, int]:
    """The '- Query N spilled X bytes' notes of a Plasma TPC-H run, as {query number: bytes written}.

    Shared with bench/tpch/ci.py, which gates the limited-memory smoke run on them (#753).
    """
    spilled = {}
    for line in lines:
        match = SPILL_NOTE.match(line.strip())
        if match:
            spilled[int(match.group(1))] = int(match.group(2))
    return spilled


def parse_plasma_table(text: str) -> dict[int, dict]:
    """The per-query results of a Plasma TPC-H run, from the Markdown table it prints."""
    outcomes = {}
    for line in text.split("\n"):
        match = ROW.match(line.strip())
        if not match:
            continue
        number = int(match.group(1))
        result = match.group(2)
        entry = {"result": result, "note": "", "rows": 0, "median_ns": None, "fastest_ns": None,
                 "slowest_ns": None, "spilled": False, "spilled_bytes": 0}
        if result == "ok":
            entry["median_ns"] = int(float(match.group(3).strip()) * 1e6)
            entry["fastest_ns"] = int(float(match.group(4).strip()) * 1e6)
            entry["slowest_ns"] = int(float(match.group(5).strip()) * 1e6)
            entry["rows"] = int(match.group(6).strip())
        outcomes[number] = entry
    lines = text.split("\n")
    for number, wrote in spilled_bytes(lines).items():
        if number in outcomes:
            outcomes[number]["spilled_bytes"] = wrote
            outcomes[number]["spilled"] = True
    for line in lines:
        line = line.strip()
        note = FAIL_NOTE.match(line)
        if note:
            number = int(note.group(1))
            if number in outcomes:
                outcomes[number]["note"] = note.group(2)
    return outcomes


def run_plasma(arguments: argparse.Namespace, folder: pathlib.Path) -> tuple[dict[int, dict], int, dict]:
    """Build and run the Plasma TPC-H binary under the memory limit; return outcomes, peak RSS, meta."""
    program = ROOT / "build" / "tpch"
    program.parent.mkdir(exist_ok=True)
    build = ["--release", "--lto", "full"] if arguments.build == "release" else []
    subprocess.run(
        ["blood", "build", "plasma.bench.tpch.main", *build, "-o", program],
        cwd=ROOT, check=True, stdout=sys.stderr,
    )
    command = [str(program), str(folder), "--format", arguments.format, "--runs", str(arguments.runs),
               "--workers", arguments.workers, "--memory-limit", arguments.memory_limit]
    if arguments.queries:
        command += ["--queries", arguments.queries]
    process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, text=True)
    lines = []
    for line in process.stdout:
        lines.append(line)
    _, status, usage = os.wait4(process.pid, 0)
    code = os.waitstatus_to_exitcode(status)
    unit = 1 if sys.platform == "darwin" else 1024
    peak = usage.ru_maxrss * unit
    text = "".join(lines)
    outcomes = parse_plasma_table(text)
    meta = {
        "compiler": output("blood", "-V"),
        "build": "--release --lto full" if arguments.build == "release" else "debug (no --release)",
        "exit_code": code,
        "raw": text,
    }
    return outcomes, peak, meta


def run_engine(name: str, arguments: argparse.Namespace, folder: pathlib.Path) -> tuple[dict[int, dict], int, dict]:
    """Run one reference engine in its streaming mode in a subprocess; return outcomes, peak RSS, meta."""
    command = [
        "uv", "run", "--script", str(ROOT / "bench" / "streaming" / "engine_runner.py"),
        "--engine", name,
        "--folder", str(folder),
        "--format", arguments.format,
        "--runs", str(arguments.runs),
        "--memory-limit", arguments.memory_limit,
    ]
    if arguments.queries:
        command += ["--queries", arguments.queries]
    # The reference engine logs to stderr when verbose; keep it out of the way unless the run fails.
    with tempfile.TemporaryFile(mode="w+") as errors:
        process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, text=True, stderr=errors)
        outcomes = {}
        meta = {"version": "", "settings": ""}
        for line in process.stdout:
            line = line.strip()
            if not line.startswith("{"):
                continue
            event = json.loads(line)
            if event.get("event") == "header":
                meta["version"] = event["version"]
                meta["settings"] = event["settings"]
            elif event.get("event") == "query":
                times = event["nanoseconds"]
                outcomes[event["query"]] = {
                    "result": event["result"],
                    "note": event["note"],
                    "rows": event["rows"],
                    "nanoseconds": times,
                    "median_ns": int(round(statistics.median(times))) if times else None,
                    "fastest_ns": min(times) if times else None,
                    "slowest_ns": max(times) if times else None,
                    "spilled": event.get("spilled", False),
                    "spilled_bytes": event.get("spilled_bytes"),
                }
        _, status, usage = os.wait4(process.pid, 0)
        code = os.waitstatus_to_exitcode(status)
        if code != 0:
            errors.seek(0)
            sys.stderr.write(errors.read())
    unit = 1 if sys.platform == "darwin" else 1024
    peak = usage.ru_maxrss * unit
    meta["exit_code"] = code
    return outcomes, peak, meta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", default="1", help="scale factor given to bench/tpch/prepare.py")
    parser.add_argument("--format", choices=["parquet", "csv"], default="parquet")
    parser.add_argument("--queries", default="", help="such as 1,3,6; all 22 if left out")
    parser.add_argument("--runs", type=int, default=3, help="timed runs per query, after one that is not timed")
    parser.add_argument("--workers", default="0", help="Plasma worker threads; 0 uses every core")
    parser.add_argument("--memory-limit", default="64MiB", help="such as 64MiB; the data must be larger than this")
    parser.add_argument("--engines", default="duckdb,polars", help=f"comma-separated subset of {','.join(ENGINES)}")
    parser.add_argument("--build", choices=["release", "debug"], default="release", help="release builds with --release --lto full, debug is faster to build")
    arguments = parser.parse_args()

    names = [name.strip() for name in arguments.engines.split(",") if name.strip()]
    if any(name not in ENGINES for name in names):
        sys.exit(f"--engines takes a subset of {', '.join(ENGINES)}")

    folder = ROOT / "bench" / "data" / "tpch" / f"sf{arguments.scale}"
    if not (folder / "queries").is_dir():
        sys.exit(f"{folder} is missing; first run: uv run --script bench/tpch/prepare.py --scale {arguments.scale}")

    changed = " with uncommitted changes" if output("git", "status", "--porcelain") else ""
    workers = "one per core" if arguments.workers == "0" else arguments.workers

    print(f"- Date: {datetime.date.today()}")
    print(f"- Machine: {machine()}")
    print(f"- OS: {platform.platform()}")
    print(f"- Plasma: {output('git', 'rev-parse', 'HEAD')}{changed}")
    print(f"- Data: TPC-H scale factor {arguments.scale}, {arguments.format}")
    print(f"- Runs: median of {arguments.runs} after one warm-up, workers: {workers}")
    print(f"- Memory limit: {arguments.memory_limit} (the data is larger than this)")
    print(flush=True)

    all_outcomes: dict[str, dict[int, dict]] = {}
    peak_rss: dict[str, int] = {}
    engine_meta: dict[str, dict] = {}
    plasma_meta: dict = {}

    print("Running Plasma ...", flush=True)
    outcomes, peak, plasma_meta = run_plasma(arguments, folder)
    all_outcomes["plasma"] = outcomes
    peak_rss["plasma"] = peak
    print(f"  peak memory: {peak / 2**30:.2f} GiB", flush=True)

    for name in names:
        print(f"Running {name} (streaming) ...", flush=True)
        outcomes, peak, meta = run_engine(name, arguments, folder)
        all_outcomes[name] = outcomes
        peak_rss[name] = peak
        engine_meta[name] = meta
        print(f"  peak memory: {peak / 2**30:.2f} GiB", flush=True)

    numbers = sorted(all_outcomes["plasma"].keys())
    engine_list = ["plasma"] + names

    print()
    header_cells = " | ".join(f"{e} (ms)" for e in engine_list)
    print(f"| Query | {header_cells} | Rows |")
    print("|---|" + "---|" * len(engine_list) + "---|")
    for number in numbers:
        cells = []
        rows = ""
        for engine_name in engine_list:
            out = all_outcomes[engine_name].get(number)
            if out is None:
                cells.append("")
                continue
            if out["result"] == "ok" and out["median_ns"] is not None:
                cells.append(milliseconds(out["median_ns"]))
                rows = rows or str(out["rows"])
            else:
                cells.append(out["result"])
        print(f"| {number} | " + " | ".join(cells) + f" | {rows} |")

    print()
    print("| Engine | Version | Settings | Peak memory (MiB) |")
    print("|---|---|---|---|")
    plasma_version = output("git", "rev-parse", "--short", "HEAD")
    print(f"| plasma | {plasma_version} | {arguments.memory_limit}, workers: {workers} | {mebibytes(peak_rss['plasma'])} |")
    for name in names:
        meta = engine_meta[name]
        print(f"| {name} | {meta['version']} | {meta['settings']} | {mebibytes(peak_rss[name])} |")

    print()
    for engine_name in engine_list:
        spilled = sorted(n for n, out in all_outcomes[engine_name].items() if out.get("spilled"))
        bytes_written = sum(out.get("spilled_bytes") or 0 for out in all_outcomes[engine_name].values())
        shown = ", ".join(str(n) for n in spilled) if spilled else "none"
        extra = f", {mebibytes(bytes_written)} MiB written" if bytes_written else ""
        print(f"- {engine_name} spilled to disk on queries: {shown}{extra}")

    print()
    for engine_name in engine_list:
        outcomes = all_outcomes[engine_name]
        ok = sum(1 for o in outcomes.values() if o["result"] == "ok")
        print(f"{engine_name}: {ok} of {len(numbers)} queries gave the right answer.")
        for number, out in sorted(outcomes.items()):
            if out["result"] != "ok" and out["note"]:
                print(f"- {engine_name}: query {number} {out['result']}: {out['note']}")

    record = {
        "suite": "streaming",
        "version": 1,
        "date": str(datetime.date.today()),
        "machine": machine(),
        "os": platform.platform(),
        "plasma": output("git", "rev-parse", "HEAD") + changed,
        "compiler": plasma_meta.get("compiler", ""),
        "build": plasma_meta.get("build", ""),
        "engines": {
            name: {"version": engine_meta[name]["version"], "settings": engine_meta[name]["settings"]}
            for name in names
        },
        "data": {"scale": arguments.scale, "format": arguments.format, "folder": str(folder.relative_to(ROOT))},
        "runs": arguments.runs,
        "warmup": 1,
        "workers": arguments.workers,
        "memory_limit": arguments.memory_limit,
        "peak_rss_bytes": peak_rss,
        "spilled_queries": {
            name: sorted(n for n, out in all_outcomes[name].items() if out.get("spilled"))
            for name in engine_list
        },
        "queries": [
            {
                "query": number,
                "engines": {
                    engine_name: all_outcomes[engine_name].get(number, {"result": "failed", "note": "did not run", "rows": 0, "spilled": False, "spilled_bytes": None})
                    for engine_name in engine_list
                },
            }
            for number in numbers
        ],
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    saved = RESULTS / f"streaming-{stamp}.json"
    saved.write_text(json.dumps(record, indent=2) + "\n")
    print(f"\nRecorded in {saved.relative_to(ROOT)}")

    all_ok = all(
        all_outcomes[e].get(n, {}).get("result") == "ok"
        for e in engine_list
        for n in numbers
    )
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
