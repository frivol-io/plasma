#!/usr/bin/env python3
"""Time each workload on one worker and on all cores, and print the speedups as Markdown."""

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
    parser.add_argument("--rows", default="8388608", help="rows in the facts table")
    parser.add_argument("--runs", default="5", help="timed runs per workload and worker count, after one that is not timed")
    parser.add_argument("--workers", default="0", help="worker threads to compare with one; 0 uses every core")
    arguments = parser.parse_args()

    program = ROOT / "build" / "scaling"
    program.parent.mkdir(exist_ok=True)
    subprocess.run(
        ["blood", "build", "plasma.bench.scaling.main", "--release", "--lto", "full", "-o", program],
        cwd=ROOT, check=True, stdout=sys.stderr,
    )

    changed = " with uncommitted changes" if output("git", "status", "--porcelain") else ""
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    print(f"- Date: {datetime.date.today()}")
    print(f"- Machine: {processor()}, {os.cpu_count()} cores, {memory:.0f} GiB memory")
    print(f"- OS: {platform.platform()}")
    print(f"- Plasma: {output('git', 'rev-parse', 'HEAD')}{changed}")
    print(f"- Compiler: {output('blood', '-V')}, --release --lto full")
    print(f"- Runs: median of {arguments.runs} after one warm-up")
    print(flush=True)
    command = [program, "--rows", arguments.rows, "--runs", arguments.runs, "--workers", arguments.workers]
    return subprocess.run(command, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
