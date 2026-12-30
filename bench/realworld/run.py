#!/usr/bin/env python3
"""Run a real-world data set bundle through Plasma, check the answers and record the results as JSON.

A bundle is a folder with a `tables.txt` (name, kind and path of every table: a file, a glob of Parquet
files, or a Delta or Iceberg table folder), `queries/NN.sql` and optional `answers/NN.txt`. The example
bundle is made by bench/realworld/prepare.py when missing; point `--bundle` at a local copy of a public
data set the same way — see bench/README.md. Every query runs once as a warm-up and then `--runs`
times, under `--memory-limit` when given. For each query the runner records the wall time of every
run and the bytes it spilled, prints a Markdown table and saves a JSON record with the same numbers and
their provenance in bench/results/realworld.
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
RESULTS = ROOT / "bench" / "results" / "realworld"
DATA = ROOT / "bench" / "data" / "realworld"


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
    parser.add_argument("--bundle", default="example", help="the bundle under bench/data/realworld, or a path to one")
    parser.add_argument("--rows", type=int, default=200_000, help="sales rows, given to prepare.py when the example bundle is made")
    parser.add_argument("--queries", default="", help="such as 1,3; all queries of the bundle if left out")
    parser.add_argument("--runs", type=int, default=3, help="timed runs per query, after one that is not timed")
    parser.add_argument("--workers", default="0", help="worker threads; 0 uses every core")
    parser.add_argument("--memory-limit", default="", help="such as 64MiB; no limit if left out")
    parser.add_argument("--morsel-rows", default="0", help="rows per morsel; 0 uses the default")
    parser.add_argument("--build", choices=["release", "debug"], default="release", help="release builds with --release --lto full, debug is faster to build")
    arguments = parser.parse_args()

    folder = pathlib.Path(arguments.bundle) if "/" in arguments.bundle else DATA / arguments.bundle
    if not (folder / "tables.txt").is_file():
        if arguments.bundle == "example":
            print(f"{folder} is missing; making it with prepare.py", file=sys.stderr)
            subprocess.run(
                ["uv", "run", "--script", str(ROOT / "bench" / "realworld" / "prepare.py"), "--rows", str(arguments.rows)],
                cwd=ROOT, check=True,
            )
        else:
            sys.exit(f"{folder} has no tables.txt; a bundle has tables.txt, queries/NN.sql and optional answers/NN.txt")

    program = ROOT / "build" / "realworld"
    program.parent.mkdir(exist_ok=True)
    build = ["--release", "--lto", "full"] if arguments.build == "release" else []
    subprocess.run(
        ["blood", "build", "plasma.bench.realworld.main", *build, "-o", program],
        cwd=ROOT, check=True, stdout=sys.stderr,
    )

    changed = " with uncommitted changes" if output("git", "status", "--porcelain") else ""
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    workers = "one per core" if arguments.workers == "0" else arguments.workers
    context = {
        "suite": "realworld",
        "version": 1,
        "date": str(datetime.date.today()),
        "machine": f"{processor()}, {os.cpu_count()} cores, {memory:.0f} GiB memory",
        "os": platform.platform(),
        "plasma": output("git", "rev-parse", "HEAD") + changed,
        "compiler": output("blood", "-V"),
        "build": "--release --lto full" if arguments.build == "release" else "debug (no --release)",
        "data": {"bundle": str(folder if folder.is_absolute() else folder.relative_to(ROOT))},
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
    print(f"- Data: real-world bundle {context['data']['bundle']}")
    print(f"- Runs: median of {arguments.runs} after one warm-up, workers: {workers}")
    if arguments.memory_limit:
        print(f"- Memory limit: {arguments.memory_limit}")
    print(flush=True)

    command = [program, folder, "--runs", str(arguments.runs), "--workers", arguments.workers,
               "--memory-limit", arguments.memory_limit, "--morsel-rows", arguments.morsel_rows]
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
        print(f"The program crashed (exit code {code}) in the last query of the table. The queries after it did not run.")

    print("\n| Query | Result | Median (ms) | Fastest (ms) | Slowest (ms) | Spilled (MiB) | Rows |")
    print("|---|---|---|---|---|---|---|")
    notes = []
    for out in outcomes:
        times = out["nanoseconds"]
        spilled = out["spilled_bytes"]
        if out["result"] in ("ok", "unchecked"):
            median = statistics.median(times)
            print(f"| {out['query']} | {out['result']} | {milliseconds(median)} | {milliseconds(min(times))} | {milliseconds(max(times))} | {mebibytes(max(spilled))} | {out['rows']} |")
        else:
            print(f"| {out['query']} | {out['result']} | | | | | {out['rows']} |")
            notes.append(f"- Query {out['query']} {out['result']}: {out['note']}")
        out["median_ns"] = int(round(statistics.median(times))) if times else None
        out["spilled_max_bytes"] = max(spilled) if spilled else 0
    print(f"\n{sum(1 for o in outcomes if o['result'] in ('ok', 'unchecked'))} of {len(outcomes)} queries ran"
          + (f", {sum(1 for o in outcomes if o['result'] == 'ok')} with the right answer." if any(o['result'] == 'ok' for o in outcomes) else "."))
    for note in notes:
        print(note)

    record = {**context, "peak_rss_bytes": peak, "queries": outcomes}
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    saved = RESULTS / f"realworld-{stamp}.json"
    saved.write_text(json.dumps(record, indent=2) + "\n")
    print(f"Recorded in {saved.relative_to(ROOT)}")
    return 0 if code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
