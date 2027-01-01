#!/usr/bin/env python3
"""Turn one Plasma TPC-H run and one `bench/compare` record into a per-query ratio table.

`bench/tpch/run.py` prints Plasma's own times as Markdown and `bench/compare/run.py` saves
DuckDB's and Polars' times as JSON. This script reads both and writes the table issue #544 asks
for — every query's median time per engine, the faster reference engine, and Plasma's ratio to
it — as Markdown and as JSON next to the records, with the machine, OS, commit, engine versions
and run protocol recorded, as the bench rules require:

    bench/results/ratio.py --plasma bench/results/tpch/plasma-sf10-....md \
        --compare bench/results/tpch/compare-....json

The output files are named after the compare record, with `ratio-` instead of `compare-`.
"""

import argparse
import datetime
import json
import pathlib
import re
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]

ROW = re.compile(r"^\| (\d+) \| (\w+) \| ([\d.]+) \| ([\d.]+) \| ([\d.]+) \| (\d+) \|$")
HEADER = re.compile(r"^- (.*?): (.*)$")


def parse_plasma(text: str) -> tuple[dict[str, str], dict[int, dict]]:
    header: dict[str, str] = {}
    rows: dict[int, dict] = {}
    for line in text.splitlines():
        found = HEADER.match(line)
        if found:
            header[found.group(1)] = found.group(2)
            continue
        found = ROW.match(line.strip())
        if found:
            number = int(found.group(1))
            rows[number] = {
                "result": found.group(2),
                "median_ms": float(found.group(3)),
                "fastest_ms": float(found.group(4)),
                "slowest_ms": float(found.group(5)),
                "rows": int(found.group(6)),
            }
    return header, rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plasma", required=True, type=pathlib.Path, help="the Markdown that bench/tpch/run.py printed")
    parser.add_argument("--compare", required=True, type=pathlib.Path, help="a compare-*.json saved by bench/compare/run.py")
    arguments = parser.parse_args()
    arguments.plasma = arguments.plasma.resolve()
    arguments.compare = arguments.compare.resolve()

    plasma_header, plasma = parse_plasma(arguments.plasma.read_text())
    record = json.loads(arguments.compare.read_text())
    folder = arguments.compare.parent
    stamp = arguments.compare.stem.removeprefix("compare-")

    engines = [name for name in ("duckdb", "polars") if name in record["engines"]]
    queries = []
    for entry in record["queries"]:
        number = entry["query"]
        times = {
            name: statistics.median(entry["engines"][name]["nanoseconds"]) / 1e6
            for name in engines
            if entry["engines"][name]["result"] == "ok"
        }
        best = min(times.values()) if times else None
        own = plasma.get(number, {})
        queries.append(
            {
                "query": number,
                "plasma_ms": own.get("median_ms"),
                "plasma_result": own.get("result", "missing"),
                "reference_ms": {name: round(ms, 1) for name, ms in times.items()},
                "best_reference_ms": round(best, 1) if best else None,
                "ratio": round(own["median_ms"] / best, 2) if best and own.get("median_ms") else None,
                "rows": own.get("rows", entry["engines"][engines[0]]["rows"]),
            }
        )

    done = [q for q in queries if q["ratio"] is not None]
    total_plasma = sum(q["plasma_ms"] for q in done)
    total_best = sum(q["best_reference_ms"] for q in done)
    record_out = {
        "suite": record["suite"],
        "date": record["date"],
        "machine": record["machine"],
        "os": record["os"],
        "plasma": record["plasma"],
        "plasma_run": plasma_header,
        "engines": record["engines"],
        "data": record["data"],
        "runs": record["runs"],
        "warmup": record["warmup"],
        "queries": queries,
        "totals": {
            "plasma_ms": round(total_plasma, 1),
            "best_reference_ms": round(total_best, 1),
            "ratio": round(total_plasma / total_best, 2) if total_best else None,
        },
    }

    lines = [
        f"# {record['data']}: Plasma vs the faster reference engine",
        "",
        f"- Date: {record['date']}",
        f"- Machine: {record['machine']}",
        f"- OS: {record['os']}",
        f"- Plasma: {record['plasma']} (built {plasma_header.get('Compiler', '?')})",
        "- Engines: " + ", ".join(f"{name} {record['engines'][name]['version']} ({record['engines'][name]['settings']})" for name in engines),
        f"- Data: {record['data']}",
        f"- Runs: median of {record['runs']} after one warm-up; every run reads the table files",
        "",
        "| Query | plasma (ms) | " + " | ".join(f"{name} (ms)" for name in engines) + " | best ref (ms) | plasma / best | Rows |",
        "|---|---|" + "---|" * len(engines) + "---|---|---|",
    ]
    for q in queries:
        cells = [f"{q['plasma_ms']:.1f}" if q["plasma_ms"] else q["plasma_result"]]
        cells += [f"{q['reference_ms'][name]:.1f}" if name in q["reference_ms"] else "failed" for name in engines]
        cells += [f"{q['best_reference_ms']:.1f}" if q["best_reference_ms"] else "-"]
        cells += [f"{q['ratio']:.2f}" if q["ratio"] else "-", str(q["rows"])]
        lines.append(f"| {q['query']} | " + " | ".join(cells) + " |")
    lines += [
        "",
        f"| total | {total_plasma:.1f} | " + " | ".join(
            f"{sum(q['reference_ms'].get(name, 0) for q in done):.1f}" for name in engines
        ) + f" | {total_best:.1f} | {total_plasma / total_best:.2f} | |",
        "",
        "Top 5 by ratio to the faster reference engine: "
        + ", ".join(f"Q{q['query']} ({q['ratio']:.2f}×)" for q in sorted(done, key=lambda q: -q["ratio"])[:5]),
        "",
        "Top 5 by absolute plasma time: "
        + ", ".join(f"Q{q['query']} ({q['plasma_ms']:.0f} ms)" for q in sorted(done, key=lambda q: -q["plasma_ms"])[:5]),
        "",
    ]
    markdown = folder / f"ratio-{stamp}.md"
    saved = folder / f"ratio-{stamp}.json"
    markdown.write_text("\n".join(lines))
    saved.write_text(json.dumps(record_out, indent=1, ensure_ascii=False) + "\n")
    print(f"Saved to {markdown.relative_to(ROOT)} and {saved.relative_to(ROOT)}")
    print(f"Total: plasma {total_plasma:.1f} ms vs best reference {total_best:.1f} ms = {total_plasma / total_best:.2f}×")
    return 0


if __name__ == "__main__":
    sys.exit(main())
