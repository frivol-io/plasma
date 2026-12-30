#!/usr/bin/env python3
"""Run the TPC-H queries through Plasma, check the answers and print the times as Markdown."""

import argparse
import datetime
import os
import pathlib
import platform
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]


def output(*command: str) -> str:
    return subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def processor() -> str:
    if sys.platform == "darwin":
        return output("sysctl", "-n", "machdep.cpu.brand_string")
    for line in pathlib.Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            return line.partition(":")[2].strip()
    return platform.machine()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", default="1", help="scale factor given to prepare.py")
    parser.add_argument("--format", choices=["parquet", "csv"], default="parquet")
    parser.add_argument("--queries", default="", help="such as 1,3,6; all 22 if left out")
    parser.add_argument("--runs", default="5", help="timed runs per query, after one that is not timed")
    parser.add_argument("--workers", default="0", help="worker threads; 0 uses every core")
    parser.add_argument("--memory-limit", default="", help="such as 64MiB; no limit if left out")
    arguments = parser.parse_args()

    folder = ROOT / "bench" / "data" / "tpch" / f"sf{arguments.scale}"
    if not (folder / "queries").is_dir():
        sys.exit(f"{folder} is missing; first run: uv run --script bench/tpch/prepare.py --scale {arguments.scale}")
    program = ROOT / "build" / "tpch"
    program.parent.mkdir(exist_ok=True)
    subprocess.run(
        ["blood", "build", "plasma.bench.tpch.main", "--release", "--lto", "full", "-o", program],
        cwd=ROOT, check=True, stdout=sys.stderr,
    )

    changed = " with uncommitted changes" if output("git", "status", "--porcelain") else ""
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    workers = "one per core" if arguments.workers == "0" else arguments.workers
    print(f"- Date: {datetime.date.today()}")
    print(f"- Machine: {processor()}, {os.cpu_count()} cores, {memory:.0f} GiB memory")
    print(f"- OS: {platform.platform()}")
    print(f"- Plasma: {output('git', 'rev-parse', 'HEAD')}{changed}")
    print(f"- Compiler: {output('blood', '-V')}, --release --lto full")
    print(f"- Data: TPC-H scale factor {arguments.scale}, {arguments.format}")
    print(f"- Runs: median of {arguments.runs} after one warm-up, workers: {workers}")
    print("- Tables: read from their files in every run")
    if arguments.memory_limit:
        print(f"- Memory limit: {arguments.memory_limit}")
    print(flush=True)

    options = ["--format", "--queries", "--runs", "--workers", "--memory-limit"]
    command = [program, folder]
    for option in options:
        value = getattr(arguments, option[2:].replace("-", "_"))
        if value:
            command += [option, value]
    process = subprocess.Popen(command)
    _, status, usage = os.wait4(process.pid, 0)
    process.returncode = code = os.waitstatus_to_exitcode(status)
    unit = 1 if sys.platform == "darwin" else 1024
    print(f"\nPeak memory: {usage.ru_maxrss * unit / 2**30:.2f} GiB")
    if code not in (0, 1, 2):
        print(f"The program crashed (exit code {code}) in the last query of the table. The queries after it did not run.")
    return 0 if code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
