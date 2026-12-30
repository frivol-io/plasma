#!/usr/bin/env python3
"""Render saved benchmark records into a results page in Markdown.

`bench/compare/run.py` saves one JSON record per run under `bench/results/<suite>/compare-*.json`,
with the machine, OS, Plasma commit, engine versions and settings, the data and the run protocol
next to the numbers, as the bench rules require. This script turns those records into one Markdown
page with a results table per record, so that numbers can be published with their provenance.

A saved run of Plasma itself (the Markdown that `bench/tpch/run.py` prints) can be merged in with
`--plasma`, so that Plasma's column sits next to the other engines' in the same table:

    bench/results/render.py                                        # every saved compare record
    bench/results/render.py bench/results/tpch/compare-2026-01-05-101500.json
    bench/results/render.py --plasma tpch-sf1.md -o page.md compare-*.json

With no record given, every `bench/results/*/compare-*.json` is rendered, oldest first. The page
is written to stdout, or to `--output`. Nothing here is edited by hand: the page is generated from
the harness output, as issue #159 requires.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_RECORDS = "bench/results/*/compare-*.json"

# The unit each suite reports its times in, as the runners print them.
UNITS = {"tpch": "ms", "clickbench": "s", "h2o": "ms"}

REQUIRED = ("suite", "date", "machine", "os", "plasma", "engines", "data", "runs", "warmup", "queries")


def unit_of(suite: str) -> str:
    return UNITS.get(suite, "ms")


def format_ns(ns: float, unit: str) -> str:
    if unit == "s":
        return f"{ns / 1e9:.3f}"
    return f"{ns / 1e6:.1f}"


def median_ns(times: list[int]) -> int:
    return int(round(statistics.median(times)))


def load_record(path: pathlib.Path) -> dict:
    """Read one JSON record that bench/compare/run.py saved, and check that it is complete."""
    record = json.loads(path.read_text())
    if not isinstance(record, dict):
        raise ValueError(f"{path}: expected a JSON object")
    missing = [key for key in REQUIRED if key not in record]
    if missing:
        raise ValueError(f"{path}: missing {', '.join(missing)}")
    if not record["queries"]:
        raise ValueError(f"{path}: no queries")
    return record


def outcome(entry: dict) -> dict:
    """One engine's result of one query: status, median in nanoseconds, rows and note."""
    times = entry.get("nanoseconds") or []
    return {
        "result": entry.get("result", "ok"),
        "median_ns": median_ns(times) if times else None,
        "rows": entry.get("rows", 0),
        "note": entry.get("note", ""),
    }


def outcomes_of(record: dict) -> dict[int, dict[str, dict]]:
    """Per query number, per engine, the normalized outcome."""
    return {q["query"]: {name: outcome(entry) for name, entry in q["engines"].items()} for q in record["queries"]}


def suite_of(data: str) -> str:
    """The suite a Plasma run's `- Data:` line names."""
    text = data.lower()
    if "tpc-h" in text:
        return "tpch"
    if "clickbench" in text:
        return "clickbench"
    if "h2o" in text or "db-benchmark" in text:
        return "h2o"
    return "other"


def parse_plasma_run(text: str) -> dict:
    """Parse the Markdown output of a Plasma runner, such as bench/tpch/run.py, into a run record.

    The header lines (`- Key: value`) become `header`, the results table (`| Query | Result |
    Median (ms) | ... | Rows |`, or one `Run k (unit)` column per run instead of the median) becomes
    `queries`, and the lines after the table become `notes`.
    """
    header: list[tuple[str, str]] = []
    notes: list[str] = []
    columns: list[str] = []
    rows: list[list[str]] = []
    for line in text.splitlines():
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if all(set(cell) <= set("-: ") for cell in cells):
                continue  # the |---|---| separator
            if not columns:
                columns = cells
            else:
                rows.append(cells)
        elif line.startswith("- "):
            if columns:
                notes.append(line)
            else:
                key, _, value = line[2:].partition(":")
                header.append((key.strip(), value.strip()))
    if not columns or "Query" not in columns:
        raise ValueError("no results table with a Query column; is this the output of a Plasma runner?")
    try:
        at_query = columns.index("Query")
        at_result = columns.index("Result")
        at_rows = columns.index("Rows")
    except ValueError as error:
        raise ValueError(f"the results table has no {error} column") from None
    medians = [i for i, name in enumerate(columns) if name.startswith("Median (")]
    runs = sorted((i, name) for i, name in enumerate(columns) if name.startswith("Run "))
    if medians:
        unit = columns[medians[0]].split("(")[1].rstrip(")")
        at_median = medians[0]
    elif runs:
        unit = runs[0][1].split("(")[1].rstrip(")")
        at_median = None
    else:
        raise ValueError("the results table has neither a Median nor a Run column")
    factor = 1e9 if unit == "s" else 1e6
    queries: dict[int, dict] = {}
    for cells in rows:
        number = int(cells[at_query])
        if at_median is not None:
            median = float(cells[at_median]) * factor if cells[at_median] else None
        else:
            times = [float(cells[i]) for i, _ in runs if cells[i]]
            median = median_ns([round(t * factor) for t in times]) if times else None
        queries[number] = {
            "result": cells[at_result],
            "median_ns": round(median) if median is not None else None,
            "rows": int(cells[at_rows]) if cells[at_rows] else 0,
            "note": "",
        }
    return {
        "header": dict(header),
        "notes": notes,
        "suite": suite_of(dict(header).get("Data", "")),
        "unit": unit,
        "queries": queries,
    }


def runs_line(record: dict) -> str:
    warmup = record.get("warmup", 0)
    if warmup == 1:
        return f"- Runs: median of {record['runs']} after one warm-up"
    if warmup:
        return f"- Runs: median of {record['runs']} after {warmup} warm-ups"
    return f"- Runs: {record['runs']} per query, no warm-up"


def provenance(record: dict, plasma_run: dict | None) -> list[str]:
    """The machine, OS, versions and settings a record was measured with."""
    lines = [
        f"- Date: {record['date']}",
        f"- Machine: {record['machine']}",
        f"- OS: {record['os']}",
        f"- Plasma: {record['plasma']}",
        "- Engines: "
        + ", ".join(f"{name} {info['version']} ({info['settings']})" for name, info in record["engines"].items()),
        f"- Data: {record['data']}",
        runs_line(record),
    ]
    if plasma_run:
        shared = {"Date", "Machine", "OS", "Data"}
        extra = [f"- {key}: {value}" for key, value in plasma_run["header"].items() if key not in shared]
        if extra:
            lines += ["", "Plasma's own run:", ""] + extra
    return lines


def comparison_table(record: dict, plasma_run: dict | None) -> list[str]:
    """One row per query, one median column per engine, Plasma first when its run is merged in."""
    unit = unit_of(record["suite"])
    engines = (["plasma"] if plasma_run else []) + list(record["engines"])
    outcomes = outcomes_of(record)
    numbers = sorted(outcomes.keys() | (set(plasma_run["queries"]) if plasma_run else set()))
    lines = [
        "| Query | " + " | ".join(f"{name} ({unit})" for name in engines) + " | Rows |",
        "|---|" + "---|" * len(engines) + "---|",
    ]
    for number in numbers:
        cells: list[str] = []
        rows = ""
        for name in engines:
            if plasma_run and name == "plasma":
                out = plasma_run["queries"].get(number)
            else:
                out = outcomes.get(number, {}).get(name)
            if out is None:
                cells.append("")
            elif out["result"] != "ok" or out["median_ns"] is None:
                cells.append(out["result"])
            else:
                cells.append(format_ns(out["median_ns"], unit))
                rows = rows or str(out["rows"])
        lines.append(f"| {number} | " + " | ".join(cells) + f" | {rows} |")
    return lines


def summary_and_notes(record: dict, plasma_run: dict | None) -> list[str]:
    """How many queries each engine got right, and why the others did not run."""
    engines = (["plasma"] if plasma_run else []) + list(record["engines"])
    outcomes = outcomes_of(record)
    numbers = sorted(outcomes.keys() | (set(plasma_run["queries"]) if plasma_run else set()))
    lines: list[str] = []
    for name in engines:
        right = 0
        for number in numbers:
            out = plasma_run["queries"].get(number) if plasma_run and name == "plasma" else outcomes.get(number, {}).get(name)
            if out and out["result"] == "ok":
                right += 1
        lines.append(f"- {name}: {right} of {len(numbers)} queries ok")
    lines.append("")
    for name in engines:
        for number in numbers:
            out = plasma_run["queries"].get(number) if plasma_run and name == "plasma" else outcomes.get(number, {}).get(name)
            if out and out["result"] != "ok" and out["note"]:
                lines.append(f"- {name}: query {number} {out['result']}: {out['note']}")
    if plasma_run:
        lines += plasma_run["notes"]
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def render_section(record: dict, plasma_run: dict | None = None, level: int = 2) -> list[str]:
    """One record as a section of the page: provenance, results table, summary and notes."""
    heading = "#" * level
    lines = [f"{heading} {record['data']} ({record['date']})", ""]
    lines += provenance(record, plasma_run)
    lines += ["", *comparison_table(record, plasma_run), "", *summary_and_notes(record, plasma_run), ""]
    return lines


def render_page(records: list[dict], plasma_runs: dict[str, dict] | None = None, title: str = "Benchmark results", level: int = 1) -> str:
    """Render the whole results page: one section per record, sorted by suite and date."""
    plasma_runs = plasma_runs or {}
    lines = [
        f"{'#' * level} {title}",
        "",
        "Generated by `bench/results/render.py` from the records saved under `bench/results/`; do not edit by hand.",
        "",
    ]
    for record in sorted(records, key=lambda r: (r["suite"], r["date"])):
        lines += render_section(record, plasma_runs.get(record["suite"]), level + 1)
    return "\n".join(lines).rstrip("\n") + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("records", nargs="*", type=pathlib.Path, help=f"compare JSON records; default: {DEFAULT_RECORDS} under the repo root")
    parser.add_argument("--plasma", action="append", default=[], type=pathlib.Path, metavar="RUN.md", help="saved Markdown output of a Plasma runner, merged as a plasma column; repeatable")
    parser.add_argument("-o", "--output", type=pathlib.Path, help="write the page to this file instead of stdout")
    parser.add_argument("--title", default="Benchmark results", help="title of the page")
    parser.add_argument("--level", type=int, default=1, help="heading level of the title; 2 to include the page in another document")
    arguments = parser.parse_args()

    paths = arguments.records or sorted(ROOT.glob(DEFAULT_RECORDS))
    if not paths:
        sys.exit(f"no records given, and none found at {DEFAULT_RECORDS}")
    try:
        records = [load_record(path) for path in paths]
        plasma_runs = {run["suite"]: run for path in arguments.plasma for run in [parse_plasma_run(path.read_text())]}
    except (ValueError, json.JSONDecodeError, OSError) as error:
        sys.exit(str(error))
    page = render_page(records, plasma_runs, title=arguments.title, level=arguments.level)
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(page)
        print(f"Wrote {arguments.output}")
    else:
        print(page, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
