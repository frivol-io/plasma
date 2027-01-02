#!/usr/bin/env python3
"""One table per performance PR: the pinned engine references next to `main` and the change.

DuckDB and Polars do not get re-run for every PR; their numbers come from a pinned references file
(see `bench/results/tpch/references-apple-m4-sf10.json`, recorded on the dev machine with
`bench/compare/run.py --scale 10`). What does run per PR are the two Plasma runs, as Markdown saved
from `bench/tpch/run.py`:

    bench/results/pr_table.py \
        --references bench/results/tpch/references-apple-m4-sf10.json \
        --main main-sf10.md --change change-sf10.md

The table has one row per query with the reference engines, `main`, the change and the delta, plus a
total row, and is printed as Markdown (or written to `--output`) so it can go into the PR body.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location("render", ROOT / "bench" / "results" / "render.py")
render = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(render)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--references", required=True, type=pathlib.Path, help="pinned references JSON, e.g. bench/results/tpch/references-apple-m4-sf10.json")
    parser.add_argument("--main", required=True, type=pathlib.Path, help="Markdown of a Plasma run on main, from bench/tpch/run.py")
    parser.add_argument("--change", required=True, type=pathlib.Path, help="Markdown of a Plasma run on the PR branch")
    parser.add_argument("--output", type=pathlib.Path, help="write the table here instead of stdout")
    arguments = parser.parse_args()

    references = json.loads(arguments.references.read_text())
    engines = list(references["engines"].items())
    main_run = render.parse_plasma_run(arguments.main.read_text())
    change_run = render.parse_plasma_run(arguments.change.read_text())
    queries = sorted({int(n) for n in references["queries"]} | set(main_run["queries"]) | set(change_run["queries"]))

    unit = main_run["unit"]
    factor = 1e9 if unit == "s" else 1e6

    def ms(ns: float | None) -> str:
        return f"{ns / factor:.1f}" if ns is not None else "-"

    engine_cols = [f"{name} {info['version']} ({unit})" for name, info in engines]
    lines = [
        f"References: {references['machine']}, {references['os']}, {references['protocol']}.",
        f"Plasma runs: `main` = {main_run['header'].get('Plasma', '?')}, change = {change_run['header'].get('Plasma', '?')}.",
        "",
        "| Query | " + " | ".join(engine_cols) + f" | main ({unit}) | change ({unit}) | Δ vs main | vs best ref |",
        "|---|" + "---|" * (len(engines) + 4),
    ]
    totals = {name: 0.0 for name, _ in engines}
    totals["main"] = 0.0
    totals["change"] = 0.0
    for number in queries:
        ref = references["queries"].get(str(number), {})
        ref_ns = {name: ref.get(name) for name, _ in engines}
        for name, ns in ref_ns.items():
            if ns is not None:
                totals[name] += ns
        m = main_run["queries"].get(number)
        c = change_run["queries"].get(number)
        m_ns = m["median_ns"] if m else None
        c_ns = c["median_ns"] if c else None
        if m_ns is not None:
            totals["main"] += m_ns
        if c_ns is not None:
            totals["change"] += c_ns
        delta = f"{(c_ns - m_ns) / m_ns * 100:+.1f}%" if m_ns and c_ns else "-"
        best = min((ns for ns in ref_ns.values() if ns is not None), default=None)
        vs_best = f"{c_ns / best:.2f}x" if best and c_ns else "-"
        lines.append(
            f"| {number} | " + " | ".join(ms(ns) for ns in ref_ns.values())
            + f" | {ms(m_ns)} | {ms(c_ns)} | {delta} | {vs_best} |"
        )
    best_total = min(totals[name] for name, _ in engines)
    lines.append(
        "| **total** | " + " | ".join(ms(totals[name]) for name, _ in engines)
        + f" | {ms(totals['main'])} | {ms(totals['change'])}"
        + f" | {(totals['change'] - totals['main']) / totals['main'] * 100:+.1f}%"
        + f" | {totals['change'] / best_total:.2f}x |"
    )
    text = "\n".join(lines) + "\n"
    if arguments.output:
        arguments.output.write_text(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
