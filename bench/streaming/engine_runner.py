#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["duckdb==2.0.1", "polars==2.2.0"]
# ///
"""Run TPC-H queries on one reference engine in its streaming mode, emitting JSON lines.

This is a subprocess of bench/streaming/run.py, which measures the peak memory of the process and
collects the JSON lines into one record. Every engine gets the same memory budget as the Plasma
run: DuckDB runs with `SET memory_limit` and spills what does not fit to a temporary directory;
the reference streaming engine takes no memory parameter, so its soft out-of-core grant
(POLARS_OOC_MEMORY_BUDGET_MB) is set to the same number of mebibytes before it is imported, and it
spills only its own operator state. Each query event records whether the engine spilled to disk
(`spilled_bytes` for DuckDB, `spilled` for the reference engine, whose verbose log reports
partitions kept out of memory), so a completed query distinguishes streaming from spilling. The
query texts, data files, run protocol and answer checks are the ones of bench/compare/run.py, so
`ok` and `WRONG` mean the same here as there.
"""

import argparse
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
TPCH_TABLES = ("region", "nation", "supplier", "customer", "part", "partsupp", "orders", "lineitem")


def first_line(error: Exception) -> str:
    return str(error).strip().splitlines()[0] if str(error).strip() else error.__class__.__name__


MEMORY = re.compile(r"^\s*([\d.]+)\s*([KMGT]?i?B?)\s*$", re.IGNORECASE)
UNITS = {"": 1, "B": 1, "KIB": 2**10, "KB": 10**3, "MIB": 2**20, "MB": 10**6,
         "GIB": 2**30, "GB": 10**9, "TIB": 2**40, "TB": 10**12}


def mebibytes(text: str) -> int:
    """The number of whole mebibytes in a memory limit such as '64MiB' or '1GiB'."""
    match = MEMORY.match(text)
    if not match:
        raise ValueError(f"cannot parse memory limit {text!r}; use a number with a unit, such as 64MiB")
    number, unit = match.group(1), match.group(2).upper()
    if unit not in UNITS:
        raise ValueError(f"unknown memory unit in {text!r}; use B, KiB, MiB, GiB or TiB")
    return int(float(number) * UNITS[unit] / 2**20)


class DuckDB:
    name = "duckdb"

    def __init__(self, memory_limit: str) -> None:
        import duckdb

        self.duckdb = duckdb
        self.con = duckdb.connect()
        self.con.execute(f"SET memory_limit = '{memory_limit}'")
        self.spill_dir = pathlib.Path(tempfile.mkdtemp(prefix="plasma-bench-spill-"))
        self.con.execute(f"SET temp_directory = '{self.spill_dir}'")

    def version(self) -> str:
        return self.duckdb.__version__

    def settings(self) -> str:
        threads = self.con.execute("SELECT current_setting('threads')").fetchone()[0]
        limit = self.con.execute("SELECT current_setting('memory_limit')").fetchone()[0]
        return f"memory_limit={limit}, {threads} threads"

    def open_tpch(self, folder: pathlib.Path, file_format: str) -> None:
        for table in TPCH_TABLES:
            file = folder / f"{table}.{file_format}"
            if not file.exists():
                sys.exit(f"{file} is missing; first run: uv run --script bench/tpch/prepare.py --scale {folder.name[2:]}")
            quoted = "'" + str(file).replace("'", "''") + "'"
            if file_format == "parquet":
                reader = f"read_parquet({quoted})"
            else:
                reader = f"read_csv({quoted}, header = true)"
            self.con.execute(f"CREATE OR REPLACE VIEW {table} AS SELECT * FROM {reader}")

    def execute(self, sql: str) -> tuple[list[str], list[tuple], int]:
        peak = 0
        stopped = threading.Event()

        def watch() -> None:
            nonlocal peak
            while not stopped.is_set():
                total = 0
                try:
                    files = list(self.spill_dir.rglob("*"))
                except OSError:
                    files = []
                for file in files:
                    try:
                        if file.is_file():
                            total += file.stat().st_size
                    except OSError:
                        pass
                peak = max(peak, total)
                stopped.wait(0.01)

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        try:
            cursor = self.con.execute(sql)
            columns = [d[0] for d in cursor.description] if cursor.description else []
            rows = cursor.fetchall()
        finally:
            stopped.set()
            watcher.join()
        return columns, rows, peak

    def close(self) -> None:
        self.con.close()
        shutil.rmtree(self.spill_dir, ignore_errors=True)


PARTITIONS = re.compile(r"building (\d+) partitions \((\d+) in memory\)")
GRANT = re.compile(r"memory grant of (\d+) bytes \((\d+) wanted\)")


class Polars:
    name = "polars"

    def __init__(self, memory_limit: str) -> None:
        # The streaming engine takes no memory parameter; its only control is this soft out-of-core
        # grant, read when the config is first used, so it must be set before the import. The verbose
        # log reports how many partitions each operator kept in memory, which is the spill signal.
        self.budget_mb = mebibytes(memory_limit)
        os.environ["POLARS_OOC_MEMORY_BUDGET_MB"] = str(self.budget_mb)
        os.environ["POLARS_VERBOSE"] = "1"

        import polars as pl

        self.pl = pl
        self.ctx = pl.SQLContext()

    def version(self) -> str:
        return self.pl.__version__

    def settings(self) -> str:
        size = getattr(self.pl, "thread_pool_size", None) or getattr(self.pl, "threadpool_size", None)
        threads = size() if size else os.cpu_count()
        return f"engine=streaming, ooc_memory_budget={self.budget_mb} MiB, {threads} threads"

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

    def execute(self, sql: str) -> tuple[list[str], list[tuple], bool]:
        # The verbose log goes to file descriptor 2 from native code, so capture it at the fd level.
        capture = tempfile.TemporaryFile(mode="w+")
        saved = os.dup(2)
        os.dup2(capture.fileno(), 2)
        try:
            frame = self.ctx.execute(sql, eager=False).collect(engine="streaming")
        finally:
            os.dup2(saved, 2)
            os.close(saved)
        capture.seek(0)
        log = capture.read()
        capture.close()
        spilled = any(int(m.group(2)) < int(m.group(1)) for m in PARTITIONS.finditer(log))
        spilled = spilled or any(int(m.group(2)) > int(m.group(1)) for m in GRANT.finditer(log))
        return frame.columns, [tuple(row) for row in frame.rows()], spilled


# The answer checks are the ones of bench/compare/run.py and bench/tpch/answer.blood.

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


def chosen(list_text: str, count: int) -> list[int]:
    if not list_text:
        return list(range(1, count + 1))
    numbers = []
    for part in list_text.split(","):
        try:
            number = int(part.strip())
        except ValueError:
            number = 0
        if number < 1 or number > count:
            sys.exit(f"'{part.strip()}' is not a TPC-H query; use numbers from 1 to {count}, such as 1,3,6")
        numbers.append(number)
    return numbers


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=["duckdb", "polars"], required=True)
    parser.add_argument("--folder", required=True, help="TPC-H data folder made by bench/tpch/prepare.py")
    parser.add_argument("--format", choices=["parquet", "csv"], default="parquet")
    parser.add_argument("--queries", default="", help="such as 1,3,6; all 22 if left out")
    parser.add_argument("--runs", type=int, default=3, help="timed runs per query, after one that is not timed")
    parser.add_argument("--memory-limit", default="64MiB", help="such as 64MiB; both engines get this budget")
    arguments = parser.parse_args()

    folder = pathlib.Path(arguments.folder)
    if not (folder / "queries").is_dir():
        sys.exit(f"{folder} is missing; first run: uv run --script bench/tpch/prepare.py --scale {folder.name[2:]}")

    engine = DuckDB(arguments.memory_limit) if arguments.engine == "duckdb" else Polars(arguments.memory_limit)
    engine.open_tpch(folder, arguments.format)

    print(json.dumps({"event": "header", "engine": engine.name, "version": engine.version(), "settings": engine.settings()}), flush=True)

    numbers = chosen(arguments.queries, 22)
    right = 0
    for number in numbers:
        sql = (folder / "queries" / f"{number}.sql").read_text().strip().rstrip(";")
        check = checker_for((folder / "answers" / f"{number}.txt").read_text(), promise_of(number))
        times: list[int] = []
        rows = 0
        status = "ok"
        note = ""
        spilled = False
        spilled_bytes = 0
        for run in range(arguments.runs + 1):
            started = time.perf_counter_ns()
            try:
                columns, result_rows, spill = engine.execute(sql)
            except Exception as error:
                status, note = "failed", first_line(error)
                break
            elapsed = time.perf_counter_ns() - started
            problem = check(columns, result_rows)
            if problem is not None:
                status, note = "WRONG", problem
                break
            if run > 0:
                times.append(elapsed)
            rows = len(result_rows)
            if isinstance(spill, bool):
                spilled = spilled or spill
            else:
                spilled_bytes = max(spilled_bytes, spill)
                spilled = spilled or spill > 0
        if status == "ok":
            right += 1
        times.sort()
        print(json.dumps({
            "event": "query",
            "query": number,
            "nanoseconds": times,
            "rows": rows,
            "result": status,
            "note": note,
            "spilled": spilled,
            "spilled_bytes": spilled_bytes if engine.name == "duckdb" else None,
        }), flush=True)

    close = getattr(engine, "close", None)
    if close is not None:
        close()
    print(json.dumps({"event": "done", "right": right, "total": len(numbers)}), flush=True)
    return 0 if right == len(numbers) else 1


if __name__ == "__main__":
    sys.exit(main())
