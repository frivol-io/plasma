"""The plan of a query as an object: drawn as HTML in a notebook, or saved as a trace for Perfetto."""

import json
import os
from html import escape

_BAR = "#2a78d6"
_CELL = "padding:2px 12px 2px 0;border:0;text-align:{};vertical-align:top;background:none"


class Plan:
    """The plan of a query, made by :meth:`LazyFrame.plan`. A notebook draws it when it is the last line of a cell.

    >>> import plasma as pm
    >>> lf = pm.DataFrame({"qty": [2, 5, 3]}).lazy().filter(pm.col("qty") > 2)
    >>> lf.plan()
    Plan: not run
    >>> lf.plan(analyze=True)  # doctest: +ELLIPSIS
    Plan: 2 rows in ... ms
    """

    def __init__(self, data: dict):
        """Wrap a document from ``LazyFrame.explain(format="json")``.

        >>> import json, plasma as pm
        >>> lf = pm.DataFrame({"a": [1]}).lazy()
        >>> pm.Plan(json.loads(lf.explain(format="json")))
        Plan: not run
        """
        self._data = data

    @property
    def data(self) -> dict:
        """The plan as the dictionary that ``LazyFrame.explain(format="json")`` describes.

        >>> import plasma as pm
        >>> plan = pm.DataFrame({"a": [1, 2]}).lazy().plan(analyze=True)
        >>> plan.data["execution"]["rows"]
        2
        """
        return self._data

    def write_trace(self, path) -> None:
        """Write the times of the run to a JSON file that https://ui.perfetto.dev opens.

        The plan must come from ``plan(analyze=True)``. Pipelines run one after another, so the file shows them
        in that order. Plasma adds up the time of a step over all workers, so the steps of a pipeline are shown
        next to each other, each as wide as its share of that time.

        >>> import json, os, tempfile
        >>> import plasma as pm
        >>> plan = pm.DataFrame({"a": [1, 2]}).lazy().plan(analyze=True)
        >>> path = os.path.join(tempfile.mkdtemp(), "trace.json")
        >>> plan.write_trace(path)
        >>> with open(path) as f:
        ...     events = json.load(f)["traceEvents"]
        >>> [e["name"] for e in events if e["ph"] == "X"]
        ['Pipeline 1', 'Scan frame_src (a)', 'Result', 'Finish']
        """
        trace = _trace(self._execution())
        with open(os.fspath(path), "w", encoding="utf-8") as f:
            json.dump(trace, f, ensure_ascii=False, indent=1)
            f.write("\n")

    def _execution(self) -> dict:
        if "execution" in self._data:
            return self._data["execution"]
        for part in self._data["parts"]:
            if part["text"].startswith("Error:"):
                raise ValueError(f"the query did not run, so there are no times to write. {part['title']}: {part['text']}")
        raise ValueError("this plan has no times, because the query did not run; use plan(analyze=True)")

    def __repr__(self) -> str:
        run = self._data.get("execution")
        return f"Plan: {_rows(run['rows'])} in {_ms(_total(run))}" if run else "Plan: not run"

    def _repr_html_(self) -> str:
        run = self._data.get("execution")
        out = ["<div>"]
        if run:
            out.append(_steps_html(run))
        for part in self._data["parts"]:
            shown = part["text"].startswith("Error:") or part["title"] == ("Note" if run else "Physical plan")
            out.append(
                f"<details{' open' if shown else ''}><summary>{escape(part['title'])}</summary>"
                f'<pre style="overflow-x:auto;margin:4px 0 12px">{escape(part["text"])}</pre></details>'
            )
        out.append("</div>")
        return "\n".join(out)


def _steps_html(run: dict) -> str:
    left, right = _CELL.format("left"), _CELL.format("right") + ";white-space:nowrap"
    facts = [f"<b>{_rows(run['rows'])}</b> in <b>{_ms(_total(run))}</b>"]
    if run["spilled_bytes"]:
        facts.append(f"{_bytes(run['spilled_bytes'])} written to temporary files")
    out = [
        f'<p style="margin:0 0 8px">{", ".join(facts)}</p>',
        '<div style="overflow-x:auto"><table style="border-collapse:collapse;font-variant-numeric:tabular-nums">',
        f'<tr><th style="{left};min-width:180px">Step</th><th style="{right}">Rows</th><th style="{right}">Worker time</th>'
        f'<th style="{left}">Share</th></tr>',
    ]
    whole = sum(step["time_ns"] for p in run["pipelines"] for step in p["operators"])
    for p in run["pipelines"]:
        facts = [_ms(p["elapsed_ns"]), f"memory {_bytes(p['memory_bytes'])}"]
        if p["spilled_bytes"]:
            facts.append(f"spilled {_bytes(p['spilled_bytes'])}")
        if p["runs"] > 1:
            facts.append(f"{p['runs']} rounds")
        out.append(f'<tr><td colspan="4" style="{left};padding-top:10px"><b>Pipeline {p["pipeline"]}</b>: {", ".join(facts)}</td></tr>')
        for depth, step in enumerate(reversed(p["operators"])):
            share = step["time_ns"] / whole if whole else 0
            bar = f'<div style="width:{share * 160:.0f}px;min-width:1px;height:10px;margin-right:6px;border-radius:0 4px 4px 0;background:{_BAR}"></div>'
            out.append(
                f'<tr><td style="{left};padding-left:{12 * (depth + 1)}px;font-family:monospace">{escape(step["operator"])}</td>'
                f'<td style="{right}">{step["rows"]:,}</td><td style="{right}">{_ms(step["time_ns"])}</td>'
                f'<td style="{left}"><div style="display:flex;align-items:center">{bar}{share:.0%}</div></td></tr>'
            )
    out.append("</table></div>")
    return "\n".join(out)


def _trace(run: dict) -> dict:
    """The run in the trace event format of Chrome, which Perfetto reads. Times are in microseconds."""
    pipelines, steps = 1, 2
    events = [
        {"ph": "M", "pid": 1, "name": "process_name", "args": {"name": "Plasma query"}},
        {"ph": "M", "pid": 1, "tid": pipelines, "name": "thread_name", "args": {"name": "Pipelines"}},
        {"ph": "M", "pid": 1, "tid": steps, "name": "thread_name", "args": {"name": "Steps, by share of worker time"}},
    ]

    def _add(track, name, start, length, args):
        events.append({"ph": "X", "pid": 1, "tid": track, "name": name, "ts": start / 1000, "dur": length / 1000, "args": args})

    now = 0
    for p in run["pipelines"]:
        facts = {k: p[k] for k in ("runs", "memory_bytes", "spilled_bytes")}
        _add(pipelines, f"Pipeline {p['pipeline']}", now, p["elapsed_ns"], facts)
        events.append({"ph": "C", "pid": 1, "name": "Reserved memory", "ts": now / 1000, "args": {"bytes": p["memory_bytes"]}})
        working = p["elapsed_ns"] - p["finish_ns"]
        whole = sum(step["time_ns"] for step in p["operators"])
        done = 0
        for step in p["operators"]:
            start = now + (working * done // whole if whole else 0)
            done += step["time_ns"]
            end = now + (working * done // whole if whole else 0)
            _add(steps, step["operator"], start, end - start, {"rows": step["rows"], "time over all workers (ms)": step["time_ns"] / 1e6})
        _add(steps, "Finish", now + working, p["finish_ns"], {})
        now += p["elapsed_ns"]
    return {"traceEvents": events, "displayTimeUnit": "ms"}


def _total(run: dict) -> int:
    return sum(p["elapsed_ns"] for p in run["pipelines"])


def _rows(n: int) -> str:
    return f"{n:,} row{'' if n == 1 else 's'}"


def _ms(ns: int) -> str:
    return f"{ns / 1e6:,.2f} ms"


def _bytes(n: int) -> str:
    for unit in ("bytes", "KiB", "MiB"):
        if n < 1024:
            return f"{n:,} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:,.1f} GiB"
