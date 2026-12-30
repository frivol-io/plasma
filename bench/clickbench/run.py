#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Download the ClickBench hits data, run the 43 queries through Plasma, print the times as Markdown
and save them as JSON in bench/results/clickbench."""

import argparse
import concurrent.futures
import datetime
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA = ROOT / "bench" / "data" / "clickbench"
QUERIES = DATA / "queries.sql"
QUERIES_SOURCE = "https://raw.githubusercontent.com/ClickHouse/ClickBench/33f74b7ddde8b9acfa6fdb398f2dd092b8d008d5/clickhouse/queries.sql"
SOURCE = "https://datasets.clickhouse.com/hits_compatible"
PARTS = 100


def output(*command: str) -> str:
    return subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def processor() -> str:
    if sys.platform == "darwin":
        return output("sysctl", "-n", "machdep.cpu.brand_string")
    for line in pathlib.Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            return line.partition(":")[2].strip()
    return platform.machine()


def download(url: str, target: pathlib.Path) -> None:
    if target.exists():
        return
    partial = target.with_suffix(".part")
    print(f"Downloading {url}", file=sys.stderr, flush=True)
    with urllib.request.urlopen(url) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out, 1 << 20)
    partial.rename(target)


def files_of(arguments: argparse.Namespace) -> tuple[pathlib.Path, list[pathlib.Path]]:
    if arguments.single:
        folder = DATA / "single"
        return folder, [folder / "hits.parquet"]
    folder = DATA / "partitioned"
    return folder, [folder / f"hits_{i}.parquet" for i in range(arguments.files)]


def fetch(arguments: argparse.Namespace) -> None:
    folder, files = files_of(arguments)
    folder.mkdir(parents=True, exist_ok=True)
    download(QUERIES_SOURCE, QUERIES)
    if arguments.single:
        download(f"{SOURCE}/athena/hits.parquet", files[0])
        return
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        jobs = [pool.submit(download, f"{SOURCE}/athena_partitioned/{f.name}", f) for f in files]
        for job in jobs:
            job.result()


def drop_caches() -> None:
    if sys.platform == "darwin":
        subprocess.run(["sudo", "purge"], check=True)
    else:
        subprocess.run(["sync"], check=True)
        subprocess.run(["sudo", "tee", "/proc/sys/vm/drop_caches"], input=b"3", stdout=subprocess.DEVNULL, check=True)


def run_query(program: pathlib.Path, folder: pathlib.Path, number: int, arguments: argparse.Namespace) -> dict:
    command = [program, folder, QUERIES, "--queries", str(number), "--runs", arguments.runs, "--workers", arguments.workers]
    if not arguments.single:
        command += ["--files", str(arguments.files)]
    if arguments.memory_limit:
        command += ["--memory-limit", arguments.memory_limit]
    if arguments.drop_caches:
        drop_caches()
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=arguments.timeout or None)
    except subprocess.TimeoutExpired:
        return {"query": number, "nanoseconds": [], "rows": 0, "answer": [], "error": f"stopped after {arguments.timeout} s"}
    if done.returncode != 0 or not done.stdout.strip():
        reason = done.stderr.strip().splitlines()[-1:] or [""]
        return {"query": number, "nanoseconds": [], "rows": 0, "answer": [], "error": f"exit code {done.returncode} {reason[0]}".strip()}
    return json.loads(done.stdout)


def seconds(ns: int) -> str:
    return f"{ns / 1e9:.3f}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    data = parser.add_mutually_exclusive_group()
    data.add_argument("--files", type=int, default=1, help=f"read the first this many of the {PARTS} files of 1M rows; default 1")
    data.add_argument("--single", action="store_true", help="read the whole dataset of 100M rows from one 14 GB file")
    parser.add_argument("--queries", default="", help="such as 1,3,6; all 43 if left out")
    parser.add_argument("--runs", default="3", help="runs per query; ClickBench takes 3")
    parser.add_argument("--workers", default="0", help="worker threads; 0 uses every core")
    parser.add_argument("--memory-limit", default="", help="such as 4GiB; no limit if left out")
    parser.add_argument("--timeout", type=int, default=0, help="stop a query after this many seconds; 0 never stops it")
    parser.add_argument("--drop-caches", action="store_true", help="clear the file cache of the OS before each query; needs sudo")
    arguments = parser.parse_args()
    if not 1 <= arguments.files <= PARTS:
        sys.exit(f"--files is {arguments.files}; use 1 to {PARTS}, or --single for the whole dataset in one file")

    fetch(arguments)
    folder, files = files_of(arguments)
    program = ROOT / "build" / "clickbench"
    program.parent.mkdir(exist_ok=True)
    subprocess.run(
        ["blood", "build", "plasma.bench.clickbench.main", "--release", "--lto", "full", "-o", program],
        cwd=ROOT, check=True, stdout=sys.stderr,
    )

    count = sum(1 for line in QUERIES.read_text().splitlines() if line.strip() and not line.startswith("--"))
    numbers = [int(n) for n in arguments.queries.split(",")] if arguments.queries else list(range(1, count + 1))
    size = sum(f.stat().st_size for f in files)
    data_text = "hits.parquet, 100M rows" if arguments.single else f"{len(files)} of the {PARTS} files of 1M rows"
    commit = output("git", "rev-parse", "HEAD")
    changed = " with uncommitted changes" if output("git", "status", "--porcelain") else ""
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    machine = f"{processor()}, {os.cpu_count()} cores, {memory:.0f} GiB memory"
    workers = "one per core" if arguments.workers == "0" else arguments.workers
    first = "cold: the OS file cache is cleared before it" if arguments.drop_caches else "first: the OS file cache is not cleared"
    print(f"- Date: {datetime.date.today()}")
    print(f"- Machine: {machine}")
    print(f"- OS: {platform.platform()}")
    print(f"- Plasma: {commit}{changed}")
    print(f"- Compiler: {output('blood', '-V')}, --release --lto full")
    print(f"- Data: ClickBench hits, {data_text}, {size / 2**30:.2f} GiB of Parquet")
    print(f"- Runs: {arguments.runs} per query in a new process, workers: {workers}; run 1 is {first}")
    if arguments.memory_limit:
        print(f"- Memory limit: {arguments.memory_limit}")
    print()
    runs = int(arguments.runs)
    print("| Query | " + " | ".join(f"Run {i + 1} (s)" for i in range(runs)) + " | Rows |")
    print("|---|" + "---|" * runs + "---|", flush=True)

    outcomes = []
    for number in numbers:
        o = run_query(program, folder, number, arguments)
        outcomes.append(o)
        times = [seconds(ns) for ns in o["nanoseconds"]] if not o["error"] else ["failed"] + [""] * (runs - 1)
        print(f"| {number} | " + " | ".join(times) + f" | {o['rows'] if not o['error'] else ''} |", flush=True)

    failed = [o for o in outcomes if o["error"]]
    print(f"\n{len(outcomes) - len(failed)} of {len(outcomes)} queries ran.")
    for o in failed:
        print(f"- Query {o['query']} failed: {o['error']}")

    record = {
        "system": "Plasma",
        "date": str(datetime.date.today()),
        "machine": machine,
        "cluster_size": 1,
        "tags": ["Blood", "column-oriented", "embedded", "stateless"],
        "load_time": 0,
        "data_size": size,
        "result": [[ns / 1e9 for ns in o["nanoseconds"]] if not o["error"] else [None] * runs for o in outcomes],
        "plasma": {
            "commit": commit + changed,
            "compiler": output("blood", "-V"),
            "os": platform.platform(),
            "data": data_text,
            "workers": workers,
            "memory_limit": arguments.memory_limit,
            "first_run": first,
        },
        "queries": [{"query": o["query"], "rows": o["rows"], "answer": o["answer"], "error": o["error"]} for o in outcomes],
    }
    results = ROOT / "bench" / "results" / "clickbench"
    results.mkdir(parents=True, exist_ok=True)
    name = "single" if arguments.single else f"files-{arguments.files}"
    saved = results / f"{datetime.datetime.now():%Y-%m-%d-%H%M%S}-{commit[:7]}-{name}.json"
    saved.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n")
    print(f"\nSaved to {saved.relative_to(ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
