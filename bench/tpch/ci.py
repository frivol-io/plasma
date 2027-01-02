#!/usr/bin/env python3
"""Compare a CI TPC-H run with the base branch, for the `bench-tpch` workflow.

`bench/tpch/run.py` prints Plasma's times as Markdown. This script reads that output and compares
it with the base branch, which the workflow runs on the same runner in the same workflow
(`--baseline-run`, so the ratios are comparable), falling back to the committed baseline (the
newest `bench/results/tpch/plasma-sf<scale>-<stamp>.md` or `.json`, `--baseline-dir`) when no
same-runner run is available. It writes:

- a JSON record under `bench/results/tpch/`, named like the saved baselines, so that a maintainer
  can commit the artifact of a run on `main` as the new baseline by hand (the workflow never
  commits anything itself);
- a Markdown comment for the pull request, with the per-query times and the % against the base;
- exit code 3 when `--gate` is given and the total time regressed by more than that factor
  (1.05 = the 5% rule in `bench/AGENTS.md`), or when not every query gave the right answer.
  A single query above `--flag` (1.5x) is only flagged in the comment, it does not gate.

With `--smoke` the script instead compares a limited-memory smoke run (`bench/tpch/run.py
--queries 1,5,6,9 --memory-limit 64MiB`) with the base branch's smoke run on the same runner
(`--baseline-run`), per query, on both the time ratio and the spilled bytes parsed from the
`- Query N spilled X bytes` notes (#741, parsing shared with `bench/streaming/run.py`). `--gate`
then fails with exit code 3 when a query gave a wrong answer, ran slower than the given factor
times the base run under the limit, or spilled where the base run did not spill (#753).

    bench/tpch/ci.py --run run.md --baseline-dir ../base/bench/results/tpch --scale 1 \
        --comment comment.md --gate 1.05
    bench/tpch/ci.py --smoke --run smoke.md --baseline-run ../base-smoke.md --scale 1 \
        --comment smoke-comment.md --gate 2
"""

from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]

# The parser for the Markdown that the Plasma runners print lives in bench/results/render.py.
_spec = importlib.util.spec_from_file_location("render", ROOT / "bench" / "results" / "render.py")
render = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(render)

# The parsing of the '- Query N spilled X bytes' notes lives in bench/streaming/run.py (#741).
_spec = importlib.util.spec_from_file_location("streaming_run", ROOT / "bench" / "streaming" / "run.py")
streaming = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(streaming)


def parse_run(path: pathlib.Path) -> dict:
    """The Markdown that bench/tpch/run.py printed, as a run record."""
    return render.parse_plasma_run(path.read_text())


def baseline_files(folder: pathlib.Path, scale: str) -> list[pathlib.Path]:
    """The saved baselines for one scale, oldest first; `ci-*.md` run outputs do not match."""
    return sorted(
        [
            *folder.glob(f"plasma-sf{scale}-[0-9]*.md"),
            *folder.glob(f"plasma-sf{scale}-[0-9]*.json"),
        ]
    )


def parse_baseline_run(path: pathlib.Path) -> dict:
    """A run of the base branch on the same runner, printed by bench/tpch/run.py, as a baseline."""
    run = parse_run(path)
    return {"path": path, "header": run["header"], "queries": run["queries"], "same_runner": True}


def parse_baseline(path: pathlib.Path) -> dict:
    """A saved baseline: the Markdown of a run, or the JSON this script writes."""
    if path.suffix == ".json":
        record = json.loads(path.read_text())
        header = dict(record.get("header") or {})
        queries = {}
        for entry in record.get("queries", []):
            number = int(entry["query"])
            median_ns = entry.get("median_ns")
            if median_ns is None and entry.get("median_ms") is not None:
                median_ns = round(entry["median_ms"] * 1e6)
            queries[number] = {"result": entry.get("result", "ok"), "median_ns": median_ns}
        return {"path": path, "header": header, "queries": queries}
    run = render.parse_plasma_run(path.read_text())
    return {"path": path, "header": run["header"], "queries": run["queries"]}


def compare(run: dict, baseline: dict | None) -> tuple[list[dict], dict]:
    """Per-query rows of the run against the baseline, and the totals the gate uses."""
    rows = []
    for number in sorted(run["queries"]):
        own = run["queries"][number]
        base = (baseline["queries"].get(number) or {}) if baseline else {}
        own_ns = own.get("median_ns")
        base_ns = base.get("median_ns")
        ratio = own_ns / base_ns if own_ns and base_ns else None
        rows.append(
            {
                "query": number,
                "result": own.get("result", "?"),
                "median_ms": round(own_ns / 1e6, 1) if own_ns else None,
                "base_median_ms": round(base_ns / 1e6, 1) if base_ns else None,
                "ratio": round(ratio, 3) if ratio else None,
                "delta_pct": round((ratio - 1) * 100, 1) if ratio else None,
                "rows": own.get("rows", 0),
            }
        )
    timed = [r for r in rows if r["median_ms"] is not None and r["base_median_ms"] is not None]
    total = round(sum(r["median_ms"] for r in timed), 1)
    base_total = round(sum(r["base_median_ms"] for r in timed), 1)
    total_ratio = round(total / base_total, 3) if base_total else None
    totals = {
        "median_ms": total,
        "base_median_ms": base_total if baseline else None,
        "ratio": total_ratio,
        "delta_pct": round((total_ratio - 1) * 100, 1) if total_ratio else None,
        "ok": sum(1 for r in rows if r["result"] == "ok"),
        "of": len(rows),
    }
    return rows, totals


def github_context() -> dict:
    """What the workflow run was, for the provenance in the saved record."""
    context = {
        "event_name": os.environ.get("GITHUB_EVENT_NAME", ""),
        "repository": os.environ.get("GITHUB_REPOSITORY", ""),
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", ""),
        "sha": os.environ.get("GITHUB_SHA", ""),
        "ref": os.environ.get("GITHUB_REF", ""),
        "head_sha": "",
        "base_sha": "",
    }
    event = os.environ.get("GITHUB_EVENT_PATH")
    if event and pathlib.Path(event).exists():
        payload = json.loads(pathlib.Path(event).read_text())
        pull = payload.get("pull_request") or {}
        context["head_sha"] = (pull.get("head") or {}).get("sha", "")
        context["base_sha"] = (pull.get("base") or {}).get("sha", "")
    return context


def record_of(args: argparse.Namespace, run: dict, rows: list[dict], totals: dict, baseline_rows: dict) -> dict:
    """The JSON record saved under bench/results/tpch/, in the shape of a saved baseline."""
    header = run["header"]
    return {
        "suite": "tpch",
        "scale": args.scale,
        "header": header,
        "date": header.get("Date", ""),
        "machine": header.get("Machine", ""),
        "os": header.get("OS", ""),
        "plasma": header.get("Plasma", ""),
        "compiler": header.get("Compiler", ""),
        "data": header.get("Data", ""),
        "runs": header.get("Runs", ""),
        "github": github_context(),
        "queries": rows,
        "totals": totals,
        "baseline": baseline_rows,
    }


def baseline_summary(baseline: dict | None, rows: list[dict], totals: dict, gate: float | None) -> dict:
    if baseline is None:
        return {"file": None, "note": "no committed baseline found"}
    return {
        "file": baseline["path"].name,
        "plasma": baseline["header"].get("Plasma", ""),
        "machine": baseline["header"].get("Machine", ""),
        "os": baseline["header"].get("OS", ""),
        "queries": [
            {
                "query": r["query"],
                "base_median_ms": r["base_median_ms"],
                "median_ms": r["median_ms"],
                "ratio": r["ratio"],
            }
            for r in rows
        ],
        "totals": {**totals, "gate_threshold": gate, "gate": None},
    }


def print_table(rows: list[dict], totals: dict) -> None:
    print("| Query | base (ms) | this run (ms) | delta vs base | ratio | result |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        base = f"{r['base_median_ms']:.1f}" if r["base_median_ms"] is not None else "-"
        own = f"{r['median_ms']:.1f}" if r["median_ms"] is not None else "-"
        delta = f"{r['delta_pct']:+.1f}%" if r["delta_pct"] is not None else "-"
        ratio = f"{r['ratio']:.2f}" if r["ratio"] is not None else "-"
        print(f"| {r['query']} | {base} | {own} | {delta} | {ratio} | {r['result']} |")
    base_total = f"{totals['base_median_ms']:.1f}" if totals["base_median_ms"] is not None else "-"
    delta = f"{totals['delta_pct']:+.1f}%" if totals["delta_pct"] is not None else "-"
    ratio = f"{totals['ratio']:.2f}" if totals["ratio"] is not None else "-"
    print(f"| **total** | **{base_total}** | **{totals['median_ms']:.1f}** | **{delta}** | **{ratio}** | {totals['ok']} of {totals['of']} ok |")


def comment_of(args: argparse.Namespace, run: dict, rows: list[dict], totals: dict, baseline: dict | None, gate_result: str | None) -> str:
    scale = args.scale
    header = run["header"]
    runner = f"{os.environ.get('RUNNER_OS', '?')}-{os.environ.get('RUNNER_ARCH', '?')} hosted runner ({os.environ.get('RUNNER_NAME', '')})"
    lines = [
        f"### TPC-H SF{scale} in CI (`bench-tpch` workflow)",
        "",
        f"- **This run**: `{header.get('Plasma', '?')[:12]}` on a {runner}, {header.get('Compiler', '')}, "
        f"{header.get('Runs', '')}, {header.get('Data', '')}",
        f"- **Answers**: {totals['ok']} of {totals['of']} queries gave the right answer"
        + ("" if totals["ok"] == totals["of"] else " — the job fails unless all 22 are right"),
    ]
    if baseline is not None:
        bh = baseline["header"]
        if baseline.get("same_runner"):
            lines += [
                f"- **Baseline**: the base branch run in this same workflow on the same runner, "
                f"Plasma `{bh.get('Plasma', '?')[:12]}`. Same machine, same data, same protocol, so the ratios are comparable.",
            ]
        else:
            lines += [
                f"- **Baseline**: `{baseline['path'].name}` from the base branch: {bh.get('Machine', '?')}, {bh.get('OS', '?')}, "
                f"Plasma `{bh.get('Plasma', '?')[:12]}`. The machines differ, so the absolute times are not comparable; the ratios are what the gate uses.",
            ]
    else:
        lines += ["- **Baseline**: none found, no gate."]
    lines += [
        "",
        "| Query | base (ms) | this run (ms) | delta vs base | ratio | rows |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        base = f"{r['base_median_ms']:.1f}" if r["base_median_ms"] is not None else "-"
        own = f"{r['median_ms']:.1f}" if r["median_ms"] is not None else r["result"]
        delta = f"{r['delta_pct']:+.1f}%" if r["delta_pct"] is not None else "-"
        ratio = f"{r['ratio']:.2f}" if r["ratio"] is not None else "-"
        flag = " :warning: >1.5x" if r["ratio"] is not None and r["ratio"] > args.flag else ""
        lines.append(f"| {r['query']} | {base} | {own} | {delta} | {ratio}{flag} | {r['rows']} |")
    base_total = f"{totals['base_median_ms']:.1f}" if totals["base_median_ms"] is not None else "-"
    delta = f"{totals['delta_pct']:+.1f}%" if totals["delta_pct"] is not None else "-"
    ratio = f"{totals['ratio']:.2f}" if totals["ratio"] is not None else "-"
    lines += [
        f"| **total** | **{base_total}** | **{totals['median_ms']:.1f}** | **{delta}** | **{ratio}** | |",
        "",
    ]
    if gate_result is not None:
        pct = f"{(args.gate - 1) * 100:.0f}%" if args.gate else "5%"
        lines.append(f"**Gate** (total must not regress by more than {pct} vs the base-branch baseline, the rule in `bench/AGENTS.md`): **{gate_result}**. A maintainer can still merge with the `perf:accepted` label and a reason.")
    flagged = [f"Q{r['query']} ({r['ratio']:.2f}x)" for r in rows if r["ratio"] is not None and r["ratio"] > args.flag]
    lines.append("**Flagged** (single query above 1.5x vs base, does not gate): " + (", ".join(flagged) if flagged else "none") + ".")
    lines += [
        "",
        "The raw run and the JSON record are in this workflow's artifacts (`tpch-sf1-...`); commit the record of a run on `main` under `bench/results/tpch/` to make it the new baseline.",
        "",
    ]
    return "\n".join(lines)


def parse_smoke_run(path: pathlib.Path) -> dict:
    """A limited-memory smoke run (bench/tpch/run.py --queries ... --memory-limit ...), with the spilled bytes per query."""
    run = parse_run(path)
    spilled = streaming.spilled_bytes(run["notes"])
    queries = {
        number: {**entry, "spilled_bytes": spilled.get(number, 0)}
        for number, entry in run["queries"].items()
    }
    return {"path": path, "header": run["header"], "notes": run["notes"], "queries": queries}


def compare_smoke(run: dict, baseline: dict | None) -> tuple[list[dict], dict]:
    """Per-query rows of a smoke run against the base branch's smoke run on the same runner."""
    rows = []
    for number in sorted(run["queries"]):
        own = run["queries"][number]
        base = (baseline["queries"].get(number) or {}) if baseline else {}
        own_ns = own.get("median_ns")
        base_ns = base.get("median_ns")
        ratio = own_ns / base_ns if own_ns and base_ns else None
        own_spilled = own.get("spilled_bytes", 0)
        base_spilled = base.get("spilled_bytes")
        rows.append(
            {
                "query": number,
                "result": own.get("result", "?"),
                "median_ms": round(own_ns / 1e6, 1) if own_ns else None,
                "base_median_ms": round(base_ns / 1e6, 1) if base_ns else None,
                "ratio": round(ratio, 3) if ratio else None,
                "delta_pct": round((ratio - 1) * 100, 1) if ratio else None,
                "spilled_bytes": own_spilled,
                "base_spilled_bytes": base_spilled,
                "new_spill": bool(own_spilled and base_spilled == 0),
            }
        )
    timed = [r for r in rows if r["ratio"] is not None]
    total = round(sum(r["median_ms"] for r in timed), 1)
    base_total = round(sum(r["base_median_ms"] for r in timed), 1)
    totals = {
        "median_ms": total,
        "base_median_ms": base_total if baseline else None,
        "ratio": round(total / base_total, 3) if timed and base_total else None,
        "ok": sum(1 for r in rows if r["result"] == "ok"),
        "of": len(rows),
        "spilled_bytes": sum(r["spilled_bytes"] for r in rows),
        "base_spilled_bytes": sum(r["base_spilled_bytes"] or 0 for r in rows) if baseline else None,
        "new_spills": [r["query"] for r in rows if r["new_spill"]],
    }
    return rows, totals


def smoke_gate(rows: list[dict], totals: dict, baseline: dict | None, gate: float) -> str:
    """The verdict of the limited-memory smoke gate: which queries regressed under the limit."""
    problems = []
    if totals["ok"] != totals["of"]:
        problems.append(f"{totals['ok']} of {totals['of']} answers right under the limit")
    if baseline is None:
        problems.append("no base-branch smoke run to compare with")
    else:
        for r in rows:
            if r["new_spill"]:
                problems.append(f"Q{r['query']} spilled {r['spilled_bytes']} bytes where the base run did not spill")
            elif r["ratio"] is not None and r["ratio"] > gate:
                problems.append(f"Q{r['query']} ran {r['ratio']:g}x the base run's time under the limit (> {gate:g}x)")
    if problems:
        return "FAIL (" + "; ".join(problems) + ")"
    ratios = [r["ratio"] for r in rows if r["ratio"] is not None]
    worst = f"{max(ratios):g}x" if ratios else "no comparable queries"
    return f"PASS (worst query {worst} <= {gate:g}x, no new spills)"


def mebibytes(n: int | None) -> str:
    """A byte count as MiB, for the tables; None (not measured) stays '-'."""
    return "-" if n is None else f"{n / 2**20:.1f}"


def print_smoke_table(rows: list[dict], totals: dict) -> None:
    print("| Query | base (ms) | smoke (ms) | ratio | base spilled (MiB) | smoke spilled (MiB) | result |")
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        base = f"{r['base_median_ms']:.1f}" if r["base_median_ms"] is not None else "-"
        own = f"{r['median_ms']:.1f}" if r["median_ms"] is not None else "-"
        ratio = f"{r['ratio']:.2f}" if r["ratio"] is not None else "-"
        print(f"| {r['query']} | {base} | {own} | {ratio} | {mebibytes(r['base_spilled_bytes'])} | {mebibytes(r['spilled_bytes'])} | {r['result']} |")
    base_total = f"{totals['base_median_ms']:.1f}" if totals["base_median_ms"] is not None else "-"
    ratio = f"{totals['ratio']:.2f}" if totals["ratio"] is not None else "-"
    print(f"| **total** | **{base_total}** | **{totals['median_ms']:.1f}** | **{ratio}** | **{mebibytes(totals['base_spilled_bytes'])}** | **{mebibytes(totals['spilled_bytes'])}** | {totals['ok']} of {totals['of']} ok |")


def smoke_comment_of(args: argparse.Namespace, run: dict, rows: list[dict], totals: dict, baseline: dict | None, gate_result: str | None) -> str:
    """The pull-request comment for the limited-memory smoke run, with the spill bytes per query."""
    header = run["header"]
    limit = header.get("Memory limit", "?")
    queries = ", ".join(f"Q{n}" for n in sorted(run["queries"]))
    runner = f"{os.environ.get('RUNNER_OS', '?')}-{os.environ.get('RUNNER_ARCH', '?')} hosted runner ({os.environ.get('RUNNER_NAME', '')})"
    lines = [
        f"### TPC-H SF{args.scale} smoke under a {limit} memory limit (`bench-tpch` workflow)",
        "",
        f"- **This run**: `{header.get('Plasma', '?')[:12]}` on a {runner}, {header.get('Compiler', '')}, "
        f"{header.get('Runs', '')}, queries {queries}",
        f"- **Answers**: {totals['ok']} of {totals['of']} queries gave the right answer under the limit",
    ]
    if baseline is not None:
        lines += [
            f"- **Baseline**: the base branch's smoke run in this same workflow on the same runner, "
            f"Plasma `{baseline['header'].get('Plasma', '?')[:12]}`. Same machine, same data, same limit, so the ratios are comparable.",
        ]
    else:
        lines += ["- **Baseline**: no base-branch smoke run, nothing to compare with."]
    lines += [
        "",
        "| Query | base (ms) | this run (ms) | ratio | base spilled (MiB) | this run spilled (MiB) | result |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        base = f"{r['base_median_ms']:.1f}" if r["base_median_ms"] is not None else "-"
        own = f"{r['median_ms']:.1f}" if r["median_ms"] is not None else r["result"]
        ratio = f"{r['ratio']:.2f}" if r["ratio"] is not None else "-"
        flag = " :warning: new spill" if r["new_spill"] else ""
        lines.append(f"| {r['query']} | {base} | {own} | {ratio} | {mebibytes(r['base_spilled_bytes'])} | {mebibytes(r['spilled_bytes'])}{flag} | {r['result']} |")
    lines.append("")
    if gate_result is not None:
        lines.append(
            f"**Smoke gate** (per query under the {limit} limit: at most {args.gate:g}x the base run's time, "
            f"and no spill where the base run did not spill; catches regressions that only exist under a memory limit, #753): **{gate_result}**."
        )
    else:
        lines.append("**Smoke gate**: not run (no `--gate` given).")
    lines += [
        "",
        "The raw smoke runs and the JSON record are in this workflow's artifacts (`tpch-sf1-...`).",
        "",
    ]
    return "\n".join(lines)


def smoke_record_of(args: argparse.Namespace, run: dict, rows: list[dict], totals: dict, baseline: dict | None, gate_result: str | None) -> dict:
    """The JSON record of a smoke run, saved next to the CI run outputs (never a committed baseline)."""
    return {
        "suite": "tpch-smoke",
        "scale": args.scale,
        "memory_limit": run["header"].get("Memory limit", ""),
        "header": run["header"],
        "github": github_context(),
        "queries": rows,
        "totals": totals,
        "baseline": {
            "file": baseline["path"].name if baseline else None,
            "plasma": baseline["header"].get("Plasma", "") if baseline else "",
            "same_runner": baseline is not None,
            "gate": gate_result,
        },
    }


def smoke_main(args: argparse.Namespace) -> int:
    """The --smoke path: compare a limited-memory smoke run with the base branch's, gate per query."""
    run = parse_smoke_run(args.run)
    baseline = parse_smoke_run(args.baseline_run) if args.baseline_run else None
    if baseline is None:
        print("warning: no base-branch smoke run given (--baseline-run); nothing to compare with")
    rows, totals = compare_smoke(run, baseline)
    print_smoke_table(rows, totals)

    gate_result = None
    if args.gate is not None:
        gate_result = smoke_gate(rows, totals, baseline, args.gate)
        print(f"Smoke gate: {gate_result}")

    saved = args.json or ROOT / "bench" / "results" / "tpch" / f"ci-sf{args.scale}-smoke-record.json"
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps(smoke_record_of(args, run, rows, totals, baseline, gate_result), indent=1, ensure_ascii=False) + "\n")
    print(f"Saved the record to {saved.relative_to(ROOT) if saved.is_relative_to(ROOT) else saved}")

    if args.comment:
        args.comment.parent.mkdir(parents=True, exist_ok=True)
        args.comment.write_text(smoke_comment_of(args, run, rows, totals, baseline, gate_result))
        print(f"Wrote the PR comment to {args.comment}")

    if gate_result is not None and gate_result.startswith("FAIL"):
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=pathlib.Path, help="the Markdown that bench/tpch/run.py printed")
    parser.add_argument("--baseline-dir", type=pathlib.Path, default=None, help="where the committed baselines are, such as ../base/bench/results/tpch on a PR; not needed with --baseline-run")
    parser.add_argument("--baseline-run", type=pathlib.Path, default=None, help="the Markdown of a run of the base branch on the same runner in the same workflow; compared directly instead of a committed baseline")
    parser.add_argument("--scale", default="1", help="scale factor, as given to prepare.py and run.py")
    parser.add_argument("--json", type=pathlib.Path, default=None, help="where to save the JSON record; the default is bench/results/tpch/plasma-sf<scale>-<stamp>.json")
    parser.add_argument("--comment", type=pathlib.Path, default=None, help="where to write the pull-request comment")
    parser.add_argument("--gate", type=float, default=None, help="fail with exit code 3 when the total regressed by more than this factor, such as 1.05, or when an answer was wrong; with --smoke, when a single query ran slower than this factor times the base run under the limit, spilled where the base run did not, or gave a wrong answer")
    parser.add_argument("--flag", type=float, default=1.5, help="flag a single query above this ratio in the comment; it does not gate")
    parser.add_argument("--smoke", action="store_true", help="compare a limited-memory smoke run (bench/tpch/run.py --queries ... --memory-limit ...) with the base branch's smoke run (--baseline-run) per query, on the time ratio and the spilled bytes; --baseline-dir and --flag do not apply")
    arguments = parser.parse_args(argv)

    if arguments.smoke:
        return smoke_main(arguments)

    run = parse_run(arguments.run)
    if arguments.baseline_run is not None:
        baseline = parse_baseline_run(arguments.baseline_run)
    else:
        found = baseline_files(arguments.baseline_dir, arguments.scale) if arguments.baseline_dir else []
        baseline = parse_baseline(found[-1]) if found else None
    if baseline is None:
        print(f"warning: no baseline given (pass --baseline-run or --baseline-dir with a plasma-sf{arguments.scale}-<stamp>.md or .json)")
    rows, totals = compare(run, baseline)
    print_table(rows, totals)

    gate_result = None
    if arguments.gate is not None:
        if totals["ok"] != totals["of"]:
            gate_result = f"FAIL ({totals['ok']} of {totals['of']} answers right)"
        elif baseline is None or totals["ratio"] is None:
            gate_result = "FAIL (no baseline to compare with)"
        elif totals["ratio"] > arguments.gate:
            gate_result = f"FAIL ({totals['ratio']:g}x > {arguments.gate:g}x)"
        else:
            gate_result = f"PASS ({totals['ratio']:g}x <= {arguments.gate:g}x)"
        print(f"Gate: {gate_result}")

    stamp = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d-%H%M%S")
    saved = arguments.json or ROOT / "bench" / "results" / "tpch" / f"plasma-sf{arguments.scale}-{stamp}.json"
    saved.parent.mkdir(parents=True, exist_ok=True)
    record = record_of(arguments, run, rows, totals, baseline_summary(baseline, rows, totals, arguments.gate))
    if gate_result is not None and record["baseline"].get("totals"):
        record["baseline"]["totals"]["gate"] = gate_result
    saved.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n")
    print(f"Saved the record to {saved.relative_to(ROOT) if saved.is_relative_to(ROOT) else saved}")

    if arguments.comment:
        arguments.comment.parent.mkdir(parents=True, exist_ok=True)
        arguments.comment.write_text(comment_of(arguments, run, rows, totals, baseline, gate_result))
        print(f"Wrote the PR comment to {arguments.comment}")

    if arguments.gate is not None and gate_result is not None and gate_result.startswith("FAIL"):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
