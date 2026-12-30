#!/usr/bin/env python3
"""Run the out-of-core workloads through Plasma under a memory limit and record the results as JSON.

The data set (bench/outofcore/prepare.py) is made when missing. Every workload runs once as a
warm-up and then `--runs` times under `--memory-limit`, which is well below the size of the data, so
the sort, join and group-by workloads spill. For each workload the runner records the wall time of
every run, the bytes it wrote to spill files and the peak memory of the whole process, prints them as
a Markdown table and saves a JSON record with the same numbers and their provenance in
bench/results/outofcore.
"""

import argparse
import datetime
import json
import os
import pathlib
import platform
import statistics
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
RESULTS = ROOT / "bench" / "results" / "outofcore"


def output(*command: str) -> str:
    return subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def processor() -> str:
    if sys.platform == "darwin":
        return output("sysctl", "-n", "machdep.cpu.brand_string")
    for line in pathlib.Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            return line.partition(":")[2].strip()
    return platform.machine()


def milliseconds(ns: float) -> str:
    return f"{ns / 1e6:.1f}"


def mebibytes(n: int) -> str:
    return f"{n / 2**20:.1f}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=1_000_000, help="rows of events; the folder name given to prepare.py. 100000000 is multi-GB")
    parser.add_argument("--items", type=int, default=100_000, help="rows of items, given to prepare.py when the data is made")
    parser.add_argument("--parts", type=int, default=8, help="Parquet files of events, given to prepare.py when the data is made")
    parser.add_argument("--format", choices=["parquet", "csv"], default="parquet")
    parser.add_argument("--queries", default="", help="such as 1,3,5; all 8 if left out")
    parser.add_argument("--runs", type=int, default=3, help="timed runs per workload, after one that is not timed")
    parser.add_argument("--workers", default="0", help="worker threads; 0 uses every core")
    parser.add_argument("--memory-limit", default="64MiB", help="memory budget of every run, such as 64MiB; the data is made larger than this")
    parser.add_argument("--morsel-rows", default="0", help="rows per morsel; 0 uses the default")
    parser.add_argument("--build", choices=["release", "debug"], default="release", help="release builds with --release --lto full, debug is faster to build")
    parser.add_argument("--row-group-rows", type=int, default=65_536, help="rows per Parquet row group, given to prepare.py when the data is made")
    arguments = parser.parse_args()

    folder = ROOT / "bench" / "data" / "outofcore" / f"rows-{arguments.rows}-{arguments.format}"
    if not (folder / "answers.txt").is_file():
        print(f"{folder} is missing; making it with prepare.py", file=sys.stderr)
        subprocess.run(
            [
                "uv", "run", "--script", str(ROOT / "bench" / "outofcore" / "prepare.py"),
                "--rows", str(arguments.rows), "--items", str(arguments.items),
                "--parts", str(arguments.parts), "--format", arguments.format,
                "--row-group-rows", str(arguments.row_group_rows),
            ],
            cwd=ROOT, check=True,
        )

    program = ROOT / "build" / "outofcore"
    program.parent.mkdir(exist_ok=True)
    build = ["--release", "--lto", "full"] if arguments.build == "release" else []
    subprocess.run(
        ["blood", "build", "plasma.bench.outofcore.main", *build, "-o", program],
        cwd=ROOT, check=True, stdout=sys.stderr,
    )

    changed = " with uncommitted changes" if output("git", "status", "--porcelain") else ""
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    workers = "one per core" if arguments.workers == "0" else arguments.workers
    context = {
        "suite": "outofcore",
        "version": 1,
        "date": str(datetime.date.today()),
        "machine": f"{processor()}, {os.cpu_count()} cores, {memory:.0f} GiB memory",
        "os": platform.platform(),
        "plasma": output("git", "rev-parse", "HEAD") + changed,
        "compiler": output("blood", "-V"),
        "build": "--release --lto full" if arguments.build == "release" else "debug (no --release)",
        "data": {
            "folder": str(folder.relative_to(ROOT)),
            "rows": arguments.rows,
            "items": arguments.items,
            "parts": arguments.parts,
            "row_group_rows": arguments.row_group_rows,
            "format": arguments.format,
        },
        "runs": arguments.runs,
        "warmup": 1,
        "workers": arguments.workers,
        "memory_limit": arguments.memory_limit,
        "morsel_rows": arguments.morsel_rows,
    }
    print(f"- Date: {context['date']}")
    print(f"- Machine: {context['machine']}")
    print(f"- OS: {context['os']}")
    print(f"- Plasma: {context['plasma']}")
    print(f"- Compiler: {context['compiler']}, build: {context['build']}")
    print(f"- Data: out-of-core {arguments.rows} events rows, {arguments.items} items, {arguments.format} in {len(list(folder.iterdir()))} files")
    print(f"- Runs: median of {arguments.runs} after one warm-up, workers: {workers}")
    print(f"- Memory limit: {arguments.memory_limit} (the data is larger than this)")
    print(flush=True)

    command = [program, folder, "--format", arguments.format, "--runs", str(arguments.runs),
               "--workers", arguments.workers, "--memory-limit", arguments.memory_limit,
               "--morsel-rows", arguments.morsel_rows]
    if arguments.queries:
        command += ["--queries", arguments.queries]
    process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, text=True)
    outcomes = []
    for line in process.stdout:
        print(line, end="", flush=True)
        if line.startswith("{"):
            outcomes.append(json.loads(line))
    _, status, usage = os.wait4(process.pid, 0)
    code = os.waitstatus_to_exitcode(status)
    unit = 1 if sys.platform == "darwin" else 1024
    peak = usage.ru_maxrss * unit
    print(f"\nPeak memory: {peak / 2**30:.2f} GiB")
    if code not in (0, 1, 2):
        print(f"The program crashed (exit code {code}) in the last workload of the table. The workloads after it did not run.")

    print("\n| Query | Workload | Result | Median (ms) | Fastest (ms) | Slowest (ms) | Spilled (MiB) | Rows |")
    print("|---|---|---|---|---|---|---|---|")
    notes = []
    for out in outcomes:
        times = out["nanoseconds"]
        spilled = out["spilled_bytes"]
        if out["result"] == "ok":
            median = statistics.median(times)
            print(f"| {out['query']} | {out['name']} | ok | {milliseconds(median)} | {milliseconds(min(times))} | {milliseconds(max(times))} | {mebibytes(max(spilled))} | {out['rows']} |")
        else:
            print(f"| {out['query']} | {out['name']} | {out['result']} | | | | | {out['rows']} |")
            notes.append(f"- Workload {out['query']} {out['result']}: {out['note']}")
        out["median_ns"] = int(round(statistics.median(times))) if times else None
        out["spilled_max_bytes"] = max(spilled) if spilled else 0
    print(f"\n{sum(1 for o in outcomes if o['result'] == 'ok')} of {len(outcomes)} workloads gave the right answer.")
    for note in notes:
        print(note)

    record = {**context, "peak_rss_bytes": peak, "queries": outcomes}
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    saved = RESULTS / f"outofcore-{stamp}.json"
    saved.write_text(json.dumps(record, indent=2) + "\n")
    print(f"Recorded in {saved.relative_to(ROOT)}")
    return 0 if code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
