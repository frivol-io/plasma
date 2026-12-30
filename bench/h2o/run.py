#!/usr/bin/env python3
"""Run the H2O db-benchmark questions through Plasma, check the answers, print the times as Markdown and record them."""

import argparse
import csv
import datetime
import os
import pathlib
import platform
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
RESULTS = ROOT / "bench" / "results" / "h2o"
ROWS = {"0.5GB": "1e7", "5GB": "1e8", "50GB": "1e9"}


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
    parser.add_argument("--size", choices=list(ROWS), default="0.5GB", help="size given to prepare.py")
    parser.add_argument("--task", choices=["groupby", "join", "all"], default="all")
    parser.add_argument("--groups", default="1e2", help="K given to prepare.py")
    parser.add_argument("--nas", default="0", help="percent of missing values given to prepare.py")
    parser.add_argument("--sorted", action="store_true", help="use the data that prepare.py made with --sorted")
    parser.add_argument("--format", choices=["csv", "parquet"], default="csv")
    parser.add_argument("--questions", default="", help="such as 1,3; all if left out")
    parser.add_argument("--runs", default="2", help="timed runs per question; the benchmark runs each twice")
    parser.add_argument("--workers", default="0", help="worker threads; 0 uses every core")
    parser.add_argument("--memory-limit", default="", help="such as 4GiB; the default limit if left out")
    parser.add_argument("--source", choices=["memory", "files"], default="memory",
                        help="memory loads the tables before the runs, as the benchmark does; files reads them in every run")
    arguments = parser.parse_args()

    rows, ordered = ROWS[arguments.size], int(arguments.sorted)
    sets = []
    if arguments.task in ("groupby", "all"):
        sets.append(("groupby", f"G1_{rows}_{arguments.groups}_{arguments.nas}_{ordered}"))
    if arguments.task in ("join", "all"):
        sets.append(("join", f"J1_{rows}_NA_{arguments.nas}_{ordered}"))
    for _, name in sets:
        if not (ROOT / "bench" / "data" / "h2o" / name / "answers.txt").exists():
            options = f"--size {arguments.size} --groups {arguments.groups} --nas {arguments.nas} --format {arguments.format}"
            sys.exit(f"bench/data/h2o/{name} is missing; first run: uv run --script bench/h2o/prepare.py {options}"
                     + (" --sorted" if ordered else ""))

    program = ROOT / "build" / "h2o"
    program.parent.mkdir(exist_ok=True)
    subprocess.run(
        ["blood", "build", "plasma.bench.h2o.main", "--release", "--lto", "full", "-o", program],
        cwd=ROOT, check=True, stdout=sys.stderr,
    )

    changed = " with uncommitted changes" if output("git", "status", "--porcelain") else ""
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    workers = "one per core" if arguments.workers == "0" else arguments.workers
    source = "loaded into memory before the runs" if arguments.source == "memory" else "read from their files in every run"
    context = {
        "date": str(datetime.date.today()),
        "machine": f"{processor()}, {os.cpu_count()} cores, {memory:.0f} GiB memory",
        "os": platform.platform(),
        "plasma": output("git", "rev-parse", "HEAD") + changed,
        "compiler": output("blood", "-V"),
        "format": arguments.format,
        "source": arguments.source,
        "workers": arguments.workers,
        "memory_limit": arguments.memory_limit,
    }
    header = [
        f"- Date: {context['date']}",
        f"- Machine: {context['machine']}",
        f"- OS: {context['os']}",
        f"- Plasma: {context['plasma']}",
        f"- Compiler: {context['compiler']}, --release --lto full",
        f"- Data: H2O db-benchmark {arguments.size}, {arguments.format}",
        f"- Runs: {arguments.runs} per question, each timed, workers: {workers}",
        f"- Tables: {source}",
    ]
    if arguments.memory_limit:
        header.append(f"- Memory limit: {arguments.memory_limit}")
    lines = header + [""]
    print("\n".join(lines), flush=True)

    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    log_rows = []
    failed = False
    for task, name in sets:
        lines += [f"## {task}: {name}", ""]
        print(f"## {task}: {name}\n", flush=True)
        with tempfile.TemporaryDirectory() as scratch:
            log = pathlib.Path(scratch) / "log.csv"
            command = [program, ROOT / "bench" / "data" / "h2o" / name, "--task", task, "--log", log]
            for option in ("--format", "--questions", "--runs", "--workers", "--memory-limit", "--source"):
                value = getattr(arguments, option[2:].replace("-", "_"))
                if value:
                    command += [option, value]
            process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
            for line in process.stdout:
                print(line, end="", flush=True)
                lines.append(line.rstrip("\n"))
            _, status, usage = os.wait4(process.pid, 0)
            code = os.waitstatus_to_exitcode(status)
            if log.exists():
                with log.open() as f:
                    log_rows += [{**row, **context} for row in csv.DictReader(f)]
        unit = 1 if sys.platform == "darwin" else 1024
        peak = f"\nPeak memory: {usage.ru_maxrss * unit / 2**30:.2f} GiB\n"
        print(peak, flush=True)
        lines.append(peak)
        if code not in (0, 1, 2):
            crash = f"The program crashed (exit code {code}) in the last question of the table. The questions after it did not run.\n"
            print(crash)
            lines.append(crash)
        failed = failed or code != 0

    report = RESULTS / f"{stamp}-{arguments.size}.md"
    report.write_text("\n".join(lines) + "\n")
    times = RESULTS / "time.csv"
    if log_rows:
        new = not times.exists()
        with times.open("a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(log_rows[0]))
            if new:
                writer.writeheader()
            writer.writerows(log_rows)
    print(f"Recorded in {report.relative_to(ROOT)} and {times.relative_to(ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
