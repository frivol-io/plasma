#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["duckdb==2.0.1", "polars==2.2.0"]
# ///
"""Run the TPC-H or ClickBench queries on other engines and print a comparison table.

The same query texts, data files and run protocol that bench/tpch and bench/clickbench use for
Plasma run here on DuckDB and Polars, so the tables can be read next to Plasma's. Like the Plasma
runs, every run reads what it needs from the data files. The machine, the engine versions and the
settings are printed above the tables and saved with them under bench/results, as the bench rules
require. A query an engine cannot run is `failed` and a wrong TPC-H answer is `WRONG`, as in the
Plasma runs, and the exit code is 1 then.
"""

import argparse
import concurrent.futures
import datetime
import json
import os
import pathlib
import platform
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
TPCH_DATA = ROOT / "bench" / "data" / "tpch"
CLICKBENCH_DATA = ROOT / "bench" / "data" / "clickbench"
TPCH_TABLES = ("region", "nation", "supplier", "customer", "part", "partsupp", "orders", "lineitem")
QUERIES_SOURCE = "https://raw.githubusercontent.com/ClickHouse/ClickBench/33f74b7ddde8b9acfa6fdb398f2dd092b8d008d5/clickhouse/queries.sql"
HITS_SOURCE = "https://datasets.clickhouse.com/hits_compatible"
PARTS = 100
ENGINES = ("duckdb", "polars")
REPORT: list[str] = []


def say(line: str = "") -> None:
    print(line, flush=True)
    REPORT.append(line)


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


def download(url: str, target: pathlib.Path) -> None:
    if target.exists():
        return
    partial = target.with_suffix(".part")
    print(f"Downloading {url}", file=sys.stderr, flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "plasma-bench (https://github.com/frivol-io/plasma)"})
    with urllib.request.urlopen(request) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out, 1 << 20)
    partial.rename(target)


class Engine:
    """One engine that runs the suite's SQL unchanged, reading the data files in every run."""

    name = ""

    def version(self) -> str:
        raise NotImplementedError

    def settings(self) -> str:
        raise NotImplementedError

    def open_tpch(self, folder: pathlib.Path, file_format: str) -> None:
        raise NotImplementedError

    def open_clickbench(self, files: list[pathlib.Path]) -> None:
        raise NotImplementedError

    def execute(self, sql: str) -> tuple[list[str], list[tuple]]:
        """The column names and rows of the query's result."""
        raise NotImplementedError

    def label(self) -> str:
        return f"{self.name} {self.version()}"


class DuckDB(Engine):
    name = "duckdb"

    def __init__(self) -> None:
        import duckdb

        self.duckdb = duckdb
        self.con = duckdb.connect()

    def version(self) -> str:
        return self.duckdb.__version__

    def settings(self) -> str:
        threads = self.con.execute("SELECT current_setting('threads')").fetchone()[0]
        return f"{threads} threads"

    @staticmethod
    def quote(path: pathlib.Path) -> str:
        return "'" + str(path).replace("'", "''") + "'"

    def open_tpch(self, folder: pathlib.Path, file_format: str) -> None:
        for table in TPCH_TABLES:
            file = folder / f"{table}.{file_format}"
            if not file.exists():
                sys.exit(f"{file} is missing; first run: uv run --script bench/tpch/prepare.py --scale {folder.name[2:]}")
            if file_format == "parquet":
                reader = f"read_parquet({self.quote(file)})"
            else:
                reader = f"read_csv({self.quote(file)}, header = true)"
            self.con.execute(f"CREATE OR REPLACE VIEW {table} AS SELECT * FROM {reader}")

    def open_clickbench(self, files: list[pathlib.Path]) -> None:
        described = self.con.execute(f"DESCRIBE SELECT * FROM read_parquet({self.quote(files[0])})").fetchall()
        items = []
        for row in described:
            name, type_name = row[0], row[1]
            quoted = f'"{name}"'
            if name == "EventDate":
                item = f"DATE '1970-01-01' + {quoted}"
            elif name == "EventTime":
                item = f"epoch_ms({quoted} * 1000)"
            elif type_name.upper() == "BLOB":
                item = f"CAST({quoted} AS VARCHAR)"
            else:
                item = quoted
            # Unquoted names in the queries fold to lower case, so the view gives lower-case names.
            items.append(f"{item} AS {name.lower()}")
        listed = "[" + ", ".join(self.quote(f) for f in files) + "]"
        self.con.execute(f"CREATE OR REPLACE VIEW hits AS SELECT {', '.join(items)} FROM read_parquet({listed})")

    def execute(self, sql: str) -> tuple[list[str], list[tuple]]:
        cursor = self.con.execute(sql)
        columns = [d[0] for d in cursor.description] if cursor.description else []
        return columns, cursor.fetchall()


class Polars(Engine):
    name = "polars"

    def __init__(self) -> None:
        import polars as pl

        self.pl = pl
        self.ctx = pl.SQLContext()

    def version(self) -> str:
        return self.pl.__version__

    def settings(self) -> str:
        size = getattr(self.pl, "thread_pool_size", None) or getattr(self.pl, "threadpool_size", None)
        return f"{size() if size else os.cpu_count()} threads"

    def open_tpch(self, folder: pathlib.Path, file_format: str) -> None:
        for table in TPCH_TABLES:
            file = folder / f"{table}.{file_format}"
            if not file.exists():
                sys.exit(f"{file} is missing; first run: uv run --script bench/tpch/prepare.py --scale {folder.name[2:]}")
            if file_format == "parquet":
                frame = self.pl.scan_parquet(str(file))
            else:
                frame = self.pl.scan_csv(str(file), has_header=True, try_parse_dates=True)
            self.ctx.register(table, frame)

    def open_clickbench(self, files: list[pathlib.Path]) -> None:
        frames = [self.pl.scan_parquet(str(f)) for f in files]
        frame = frames[0] if len(frames) == 1 else self.pl.concat(frames)
        # The files store texts as bytes, EventDate as days and EventTime as seconds since 1970.
        # Polars matches unquoted names case-sensitively, so the columns keep their names.
        exprs = []
        for name, dtype in frame.collect_schema().items():
            if name == "EventDate":
                exprs.append(self.pl.col(name).cast(self.pl.Date).alias(name))
            elif name == "EventTime":
                exprs.append((self.pl.col(name) * 1_000_000).cast(self.pl.Datetime("us")).alias(name))
            elif dtype == self.pl.Binary:
                exprs.append(self.pl.col(name).cast(self.pl.String).alias(name))
        if exprs:
            frame = frame.with_columns(exprs)
        self.ctx.register("hits", frame)

    def execute(self, sql: str) -> tuple[list[str], list[tuple]]:
        frame = self.ctx.execute(sql).collect()
        return frame.columns, [tuple(row) for row in frame.rows()]


def make_engine(name: str) -> Engine:
    return {"duckdb": DuckDB, "polars": Polars}[name]()


class Outcome:
    def __init__(self) -> None:
        self.times: list[int] = []  # nanoseconds, sorted from the fastest run to the slowest
        self.rows = 0
        self.status = "ok"  # ok | WRONG | failed
        self.note = ""


def first_line(error: Exception) -> str:
    return str(error).strip().splitlines()[0] if str(error).strip() else error.__class__.__name__


def measure(engine: Engine, sql: str, runs: int, warmup: int, check=None) -> Outcome:
    out = Outcome()
    for run in range(runs + warmup):
        started = time.perf_counter_ns()
        try:
            columns, rows = engine.execute(sql)
        except Exception as error:
            out.status, out.note = "failed", first_line(error)
            return out
        elapsed = time.perf_counter_ns() - started
        if check is not None:
            note = check(columns, rows)
            if note is not None:
                out.status, out.note = "WRONG", note
                return out
        if run >= warmup:
            out.times.append(elapsed)
        out.rows = len(rows)
    out.times.sort()
    return out


def chosen(list_text: str, count: int, what: str) -> list[int]:
    if not list_text:
        return list(range(1, count + 1))
    numbers = []
    for part in list_text.split(","):
        try:
            number = int(part.strip())
        except ValueError:
            number = 0
        if number < 1 or number > count:
            sys.exit(f"'{part.strip()}' is not a {what} query; use numbers from 1 to {count}, such as 1,3,6")
        numbers.append(number)
    return numbers


def query_lines(text: str) -> list[str]:
    out = []
    for line in text.split("\n"):
        query = line.strip()
        if not query or query.startswith("--"):
            continue
        out.append(query[:-1] if query.endswith(";") else query)
    return out


# The answer checks are the ones of bench/tpch/answer.blood, so that `ok` and `WRONG` here mean the
# same as in the Plasma runs.

# What a query promises about its rows: the output columns that ORDER BY sorts on, and those that
# hold an average or a ratio.
PROMISES = {
    1: ([0, 1], [6, 7, 8]),
    2: ([0, 2, 1, 3], []),
    3: ([1, 2], []),
    5: ([1], []),
    6: ([], []),
    7: ([0, 1, 2], []),
    8: ([0], [1]),
    9: ([0, 1], []),
    10: ([2], []),
    11: ([1], []),
    13: ([1, 0], []),
    14: ([], [0]),
    16: ([3, 0, 1, 2], []),
    17: ([], [0]),
    18: ([4, 3], []),
    19: ([], []),
    21: ([1, 0], []),
}


def promise_of(query: int) -> tuple[list[int], list[int]]:
    return PROMISES.get(query, ([0], []))


# A header line, then one line per row, with `|` between the cells. An empty cell is null.
def parse_answer(text: str) -> tuple[int, list[list[str | None]]]:
    lines = text.split("\n")
    columns = len(lines[0].split("|"))
    rows = []
    for line in lines[1:]:
        if line or columns == 1:
            rows.append([cell if cell else None for cell in line.split("|")])
    if text.endswith("\n") and columns == 1:
        rows.pop()
    return columns, rows


def cell_of(value) -> str | None:
    return None if value is None else str(value)


def checker_for(answer_text: str, promise: tuple[list[int], list[int]]):
    want = parse_answer(answer_text)

    def check(columns: list[str], rows: list[tuple]) -> str | None:
        got = (len(columns), [[cell_of(v) for v in row] for row in rows])
        return difference(got, want, promise)

    return check


# The first difference, or nothing if the result is right.
def difference(got, want, promise) -> str | None:
    keys, approximate = promise
    if got[0] != want[0]:
        return f"{got[0]} columns instead of {want[0]}"
    if len(got[1]) != len(want[1]):
        return f"{len(got[1])} rows instead of {len(want[1])}"
    for r in range(len(got[1])):
        for k in keys:
            if not same_cell(got[1][r][k], want[1][r][k], k in approximate):
                return f"row {r + 1} is {shown(got[1][r])} instead of {shown(want[1][r])}"
    start = 0
    count = len(got[1])
    while start < count:
        end = start + 1
        while end < count and same_keys(want[1][start], want[1][end], keys):
            end += 1
        # Rows with the same keys may come in any order.
        taken = [False] * (end - start)
        for r in range(start, end):
            for w in range(start, end):
                if taken[w - start] or not same_row(got[1][r], want[1][w], promise):
                    continue
                taken[w - start] = True
                break
            else:
                return f"row {r + 1} is {shown(got[1][r])} instead of {shown(want[1][r])}"
        start = end
    return None


def same_keys(a, b, keys) -> bool:
    return all(a[k] == b[k] for k in keys)


def same_row(got, want, promise) -> bool:
    keys, approximate = promise
    return all(same_cell(got[c], want[c], c in approximate) for c in range(len(got)))


# Exact columns have to be equal, and approximate ones may differ by one in the last digit.
def same_cell(got, want, approximate: bool) -> bool:
    if got is None or want is None:
        return got == want
    if not approximate:
        return plain(got) == plain(want)
    try:
        x = float(got)
        y = float(want)
    except ValueError:
        return got == want
    allowed = 0.0 if "e" in got else 10.0 ** -decimals_of(got)
    return abs(x - y) <= allowed + 1e-12 * abs(y)


def decimals_of(number: str) -> int:
    at = number.find(".")
    return 0 if at < 0 else len(number) - at - 1


# `1.50` and `1.5` are the same number. Anything else stays as it is.
def plain(text: str) -> str:
    digits = False
    points = 0
    for i, ch in enumerate(text):
        if ch == ".":
            points += 1
        elif "0" <= ch <= "9":
            digits = True
        elif not (i == 0 and ch == "-"):
            return text
    if not digits or points != 1:
        return text
    end = len(text)
    while text[end - 1] == "0":
        end -= 1
    if text[end - 1] == ".":
        end -= 1
    return text[:end]


def shown(row) -> str:
    return "|".join("NULL" if cell is None else cell for cell in row)


def milliseconds(ns: int) -> str:
    return f"{ns / 1e6:.1f}"


def seconds(ns: int) -> str:
    return f"{ns / 1e9:.3f}"


def files_of(arguments: argparse.Namespace) -> tuple[pathlib.Path, list[pathlib.Path]]:
    if arguments.single:
        folder = CLICKBENCH_DATA / "single"
        return folder, [folder / "hits.parquet"]
    folder = CLICKBENCH_DATA / "partitioned"
    return folder, [folder / f"hits_{i}.parquet" for i in range(arguments.files)]


def fetch(arguments: argparse.Namespace) -> None:
    folder, files = files_of(arguments)
    folder.mkdir(parents=True, exist_ok=True)
    CLICKBENCH_DATA.mkdir(parents=True, exist_ok=True)
    download(QUERIES_SOURCE, CLICKBENCH_DATA / "queries.sql")
    if arguments.single:
        download(f"{HITS_SOURCE}/athena/hits.parquet", files[0])
        return
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        jobs = [pool.submit(download, f"{HITS_SOURCE}/athena_partitioned/{f.name}", f) for f in files]
        for job in jobs:
            job.result()


def print_header(engines: list[Engine]) -> dict:
    commit = output("git", "rev-parse", "HEAD")
    changed = " with uncommitted changes" if output("git", "status", "--porcelain") else ""
    say(f"- Date: {datetime.date.today()}")
    say(f"- Machine: {machine()}")
    say(f"- OS: {platform.platform()}")
    say(f"- Plasma: {commit}{changed} (its own runs are separate; see bench/README.md)")
    say("- Engines: " + ", ".join(f"{e.label()} ({e.settings()})" for e in engines))
    return {
        "date": str(datetime.date.today()),
        "machine": machine(),
        "os": platform.platform(),
        "plasma": commit + changed,
        "engines": {e.name: {"version": e.version(), "settings": e.settings()} for e in engines},
    }


def print_comparison(numbers: list[int], engines: list[Engine], outcomes: dict, unit: str, formatter) -> int:
    say()
    say("| Query | " + " | ".join(f"{e.label()} ({unit})" for e in engines) + " | Rows |")
    say("|---|" + "---|" * len(engines) + "---|")
    ran = {e.name: 0 for e in engines}
    for number in numbers:
        cells = []
        rows = ""
        for engine in engines:
            out = outcomes[engine.name][number]
            if out.status == "ok":
                ran[engine.name] += 1
                cells.append(formatter(statistics.median(out.times)))
                rows = rows or str(out.rows)
            else:
                cells.append(out.status)
        say(f"| {number} | " + " | ".join(cells) + f" | {rows} |")
    say()
    for engine in engines:
        say(f"{engine.label()}: {ran[engine.name]} of {len(numbers)} queries ran.")
    return sum(ran.values())


def record_queries(numbers: list[int], engines: list[Engine], outcomes: dict) -> list[dict]:
    queries = []
    for number in numbers:
        entry = {"query": number, "engines": {}}
        for engine in engines:
            out = outcomes[engine.name][number]
            entry["engines"][engine.name] = {
                "nanoseconds": out.times,
                "rows": out.rows,
                "result": out.status,
                "note": out.note,
            }
        queries.append(entry)
    return queries


def run_tpch(arguments: argparse.Namespace, engines: list[Engine]) -> dict:
    folder = TPCH_DATA / f"sf{arguments.scale}"
    if not (folder / "queries").is_dir():
        sys.exit(f"{folder} is missing; first run: uv run --script bench/tpch/prepare.py --scale {arguments.scale}")
    numbers = chosen(arguments.queries, 22, "TPC-H")
    for engine in engines:
        engine.open_tpch(folder, arguments.format)
    say(f"- Data: TPC-H scale factor {arguments.scale}, {arguments.format}")
    say(f"- Runs: median of {arguments.runs} after one warm-up; every run reads the table files")
    outcomes = {e.name: {} for e in engines}
    for number in numbers:
        sql = (folder / "queries" / f"{number}.sql").read_text().strip().rstrip(";")
        check = checker_for((folder / "answers" / f"{number}.txt").read_text(), promise_of(number))
        for engine in engines:
            outcomes[engine.name][number] = measure(engine, sql, arguments.runs, warmup=1, check=check)
    print_comparison(numbers, engines, outcomes, "ms", lambda ns: milliseconds(ns))
    for engine in engines:
        say()
        say(f"### {engine.label()}")
        say()
        say("| Query | Result | Median (ms) | Fastest (ms) | Slowest (ms) | Rows |")
        say("|---|---|---|---|---|---|")
        right = 0
        notes = []
        for number in numbers:
            out = outcomes[engine.name][number]
            if out.status == "ok":
                right += 1
                say(
                    f"| {number} | ok | {milliseconds(statistics.median(out.times))} | "
                    f"{milliseconds(out.times[0])} | {milliseconds(out.times[-1])} | {out.rows} |"
                )
            else:
                say(f"| {number} | {out.status} | | | | |")
                notes.append(f"- {engine.label()}: query {number} {out.status}: {out.note}")
        say(f"\n{right} of {len(numbers)} queries gave the right answer.")
        for note in notes:
            say(note)
    return {
        "data": f"TPC-H scale factor {arguments.scale}, {arguments.format}",
        "runs": arguments.runs,
        "warmup": 1,
        "queries": record_queries(numbers, engines, outcomes),
    }


def run_clickbench(arguments: argparse.Namespace, engines: list[Engine]) -> dict:
    fetch(arguments)
    _, files = files_of(arguments)
    sources = query_lines((CLICKBENCH_DATA / "queries.sql").read_text())
    numbers = chosen(arguments.queries, len(sources), "ClickBench")
    for engine in engines:
        engine.open_clickbench(files)
    size = sum(f.stat().st_size for f in files)
    data_text = "hits.parquet, 100M rows" if arguments.single else f"{len(files)} of the {PARTS} files of 1M rows"
    say(f"- Data: ClickBench hits, {data_text}, {size / 2**30:.2f} GiB of Parquet")
    say(f"- Runs: {arguments.runs} per query in one process; run 1 warms the file cache")
    outcomes = {e.name: {} for e in engines}
    for number in numbers:
        sql = sources[number - 1]
        for engine in engines:
            outcomes[engine.name][number] = measure(engine, sql, arguments.runs, warmup=0)
    print_comparison(numbers, engines, outcomes, "s", seconds)
    for engine in engines:
        say()
        say(f"### {engine.label()}")
        say()
        say("| Query | " + " | ".join(f"Run {i + 1} (s)" for i in range(arguments.runs)) + " | Rows |")
        say("|---|" + "---|" * arguments.runs + "---|")
        failed = 0
        for number in numbers:
            out = outcomes[engine.name][number]
            if out.status == "failed":
                failed += 1
                cells = [str(number), "failed"] + [""] * (arguments.runs - 1) + [""]
                say("| " + " | ".join(cells) + " |")
                say(f"- {engine.label()}: query {number} failed: {out.note}")
            else:
                times = [seconds(ns) for ns in out.times]
                say(f"| {number} | " + " | ".join(times) + f" | {out.rows} |")
        say(f"\n{len(numbers) - failed} of {len(numbers)} queries ran.")
    return {
        "data": f"ClickBench hits, {data_text}, {size / 2**30:.2f} GiB of Parquet",
        "runs": arguments.runs,
        "warmup": 0,
        "queries": record_queries(numbers, engines, outcomes),
    }


def save(arguments: argparse.Namespace, engines: list[Engine], header: dict, record: dict) -> bool:
    results = ROOT / "bench" / "results" / arguments.suite
    results.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.datetime.now():%Y-%m-%d-%H%M%S}"
    markdown = results / f"compare-{stamp}.md"
    markdown.write_text("\n".join(REPORT) + "\n")
    record = {"suite": arguments.suite, **header, **record}
    saved = results / f"compare-{stamp}.json"
    saved.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n")
    say(f"\nSaved to {markdown.relative_to(ROOT)} and {saved.relative_to(ROOT)}")
    return all(
        entry["engines"][engine.name]["result"] == "ok"
        for entry in record["queries"]
        for engine in engines
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["tpch", "clickbench"], default="tpch", help="which suite to run; TPC-H if left out")
    parser.add_argument("--engines", default="duckdb,polars", help="comma-separated subset of duckdb,polars")
    parser.add_argument("--scale", default="1", help="TPC-H scale factor given to bench/tpch/prepare.py")
    parser.add_argument("--format", choices=["parquet", "csv"], default="parquet", help="TPC-H table files")
    parser.add_argument("--queries", default="", help="such as 1,3,6; all of the suite if left out")
    parser.add_argument("--runs", default="", help="timed runs per query; 5 for TPC-H after one warm-up, 3 for ClickBench")
    parser.add_argument("--files", type=int, default=1, help=f"ClickBench: the first this many of the {PARTS} files of 1M rows; default 1")
    parser.add_argument("--single", action="store_true", help="ClickBench: the whole data set of 100M rows from one file")
    arguments = parser.parse_args()
    names = [name.strip() for name in arguments.engines.split(",") if name.strip()]
    if not names or any(name not in ENGINES for name in names):
        sys.exit(f"--engines takes a non-empty subset of {', '.join(ENGINES)}")
    engines = [make_engine(name) for name in names]
    arguments.runs = int(arguments.runs) if arguments.runs else (5 if arguments.suite == "tpch" else 3)
    if arguments.runs < 1:
        sys.exit("--runs is 0; use at least 1")
    if arguments.suite == "clickbench" and not 1 <= arguments.files <= PARTS:
        sys.exit(f"--files is {arguments.files}; use 1 to {PARTS}, or --single for the whole data set in one file")

    header = print_header(engines)
    if arguments.suite == "tpch":
        record = run_tpch(arguments, engines)
    else:
        record = run_clickbench(arguments, engines)
    return 0 if save(arguments, engines, header, record) else 1


if __name__ == "__main__":
    sys.exit(main())
