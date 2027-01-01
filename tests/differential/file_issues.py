"""File the mismatches of a differential run as GitHub issues.

The nightly job (``.github/workflows/differential.yml``) runs the harness with
``--minimize --json report.json`` and hands the report to this script. Every
mismatch in the report that the checked-in skip list does not cover becomes one
issue carrying the minimized reproduction; a source that already has an open
issue gets a comment on that issue instead of a duplicate. Records covered by
the skip list never produce an issue, so a run whose only differences are known
skips files nothing.

    uv run python tests/differential/file_issues.py report.json --dry-run
    GITHUB_REPOSITORY=frivol-io/plasma uv run python tests/differential/file_issues.py report.json

>>> issue_title({"source": "tests/x.test:3", "kind": "query"})
'[differential] tests/x.test:3 (query)'
>>> skip_reason("tests/a/b.test:12", {"tests/a/b.test:12": "known", "tests/a/": "dir"})
'known'
>>> skip_reason("tests/a/c.test:3", {"tests/a/": "dir"})
'dir'
>>> skip_reason("generated:count_all", {"generated:count_all": "seeded"})
'seeded'
>>> skip_reason("tests/a/c.test:3", {"tests/a/b.test": "file"}) is None
True
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import wire

HERE = Path(__file__).resolve().parent
DEFAULT_SKIP_LIST = HERE / "skip.list"
TITLE_PREFIX = "[differential]"
MAX_ROWS_IN_ISSUE = 20


def load_report(path: Path) -> dict:
    """Load a ``--json`` report written by the harness."""
    return json.loads(path.read_text(encoding="utf-8"))


def load_skips(path: Path) -> dict[str, str]:
    """Load a skip list, one ``key # reason`` per line, like the harness does.

    >>> import tempfile, pathlib
    >>> with tempfile.TemporaryDirectory() as d:
    ...     p = pathlib.Path(d) / "skip.list"
    ...     _ = p.write_text("tests/x.test:1 # known\\n\\n# comment\\ngenerated:q # seeded\\n")
    ...     load_skips(p)
    {'tests/x.test:1': 'known', 'generated:q': 'seeded'}
    """
    skips: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, _, reason = line.partition("#")
            if key.strip():
                skips[key.strip()] = reason.strip()
    return skips


def _path_part(source: str) -> str:
    head, sep, tail = source.rpartition(":")
    if sep and tail.isdigit():
        return head
    return source


def skip_reason(source: str, skips: dict[str, str]) -> str | None:
    """The skip-list reason covering ``source`` (``path:line`` or ``generated:name``), if any."""
    if source in skips:
        return skips[source]
    path = _path_part(source)
    if path in skips:
        return skips[path]
    for entry, reason in skips.items():
        if entry.endswith("/") and (path + "/").startswith(entry):
            return reason
    return None


def new_mismatches(report: dict, skips: dict[str, str]) -> list[dict]:
    """The report's mismatches that the skip list does not cover — the ones to file."""
    return [m for m in report.get("mismatches", []) if skip_reason(str(m.get("source", "")), skips) is None]


def issue_title(m: dict) -> str:
    """One stable title per mismatch source, so re-runs can find the open issue."""
    return f"{TITLE_PREFIX} {m['source']} ({m.get('kind', 'query')})"


def _side_block(side: dict) -> str:
    if side.get("error"):
        return f"ERROR {side['error']}"
    rows = side.get("rows") or []
    n = len(rows)
    return f"{n} row{'s' if n != 1 else ''}\n{wire.format_rows(rows, max_shown=MAX_ROWS_IN_ISSUE)}"


def issue_body(m: dict, report: dict, run_url: str = "") -> str:
    """The issue body: source, both engines' results and the minimized reproduction."""
    engine = f"{report.get('engine', '')} {report.get('engine_version', '')}".strip()
    counts = report.get("counts", {})
    head = (
        f"Differential mismatch between Plasma and {engine}, found by the nightly differential run"
        + (f" ([workflow run]({run_url}))" if run_url else "")
        + "."
    )
    sql = (m.get("sql") or "").strip()
    minimized = (m.get("minimized") or "").strip() or sql
    lines = [
        head,
        "",
        f"- **source:** `{m['source']}`",
        f"- **kind:** {m.get('kind', '')}",
        f"- **detail:** {m.get('detail', '')}",
        f"- **counts:** {counts.get('total', 0)} total, {counts.get('agree', 0)} agree, "
        f"{counts.get('mismatch', 0)} mismatch, {counts.get('skip', 0)} skip",
        "",
        "**Query**",
        "",
        "```sql",
        sql,
        "```",
        "",
        "**Minimized reproduction**",
        "",
        "```sql",
        minimized,
        "```",
        "",
        "**Plasma**",
        "",
        "```",
        _side_block(m.get("plasma", {})),
        "```",
        "",
        f"**Reference ({engine})**",
        "",
        "```",
        _side_block(m.get("reference", {})),
        "```",
        "",
        f"If this difference is expected, add `{m['source']}` to `tests/differential/skip.list` with a "
        "reason; otherwise it is a wrong-answer bug in Plasma. See `docs/internals/differential-testing.md`.",
    ]
    return "\n".join(lines) + "\n"


def run_gh(args: list[str]) -> str:
    """Run one ``gh`` command and return its stdout; raise with stderr on failure."""
    proc = subprocess.run(["gh", *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def open_differential_issues(repo: str, gh=run_gh) -> list[dict]:
    """Open issues this script filed earlier (recognizable by the title prefix)."""
    out = gh(["issue", "list", "--repo", repo, "--state", "open", "--limit", "200", "--json", "number,title"])
    return [i for i in json.loads(out or "[]") if str(i.get("title", "")).startswith(TITLE_PREFIX)]


def find_open_issue(issues: list[dict], source: str) -> int | None:
    """The number of the open issue filed for ``source``, if any.

    >>> find_open_issue([{"number": 7, "title": "[differential] tests/x.test:3 (query)"}], "tests/x.test:3")
    7
    >>> find_open_issue([{"number": 7, "title": "[differential] tests/x.test:3 (query)"}], "tests/y.test:1") is None
    True
    """
    for issue in issues:
        if source in str(issue.get("title", "")):
            return int(issue["number"])
    return None


def file_mismatch(repo: str, m: dict, report: dict, run_url: str, gh=run_gh) -> str:
    """Create the issue for one mismatch, or comment on the open issue for the same source."""
    title = issue_title(m)
    body = issue_body(m, report, run_url)
    existing = find_open_issue(open_differential_issues(repo, gh), str(m["source"]))
    if existing is not None:
        gh(["issue", "comment", str(existing), "--repo", repo, "--body", body])
        return f"commented on existing issue #{existing}"
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write(body)
        body_file = f.name
    try:
        gh(["issue", "create", "--repo", repo, "--title", title, "--body-file", body_file])
    finally:
        os.unlink(body_file)
    return "created issue"


def main(argv: list[str] | None = None, gh=run_gh) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", type=Path, help="the --json report written by the harness")
    parser.add_argument("--skip-list", type=Path, default=DEFAULT_SKIP_LIST, help="checked-in baseline of known differences")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="owner/repo to file issues in (default: $GITHUB_REPOSITORY)")
    parser.add_argument("--run-url", default=os.environ.get("GITHUB_RUN_URL", ""), help="workflow run URL to link in the issue")
    parser.add_argument("--dry-run", action="store_true", help="print the issues instead of calling gh")
    args = parser.parse_args(argv)

    report = load_report(args.report)
    skips = load_skips(args.skip_list)
    todo = new_mismatches(report, skips)
    counts = report.get("counts", {})
    if not todo:
        print(
            f"nothing to file: {counts.get('mismatch', 0)} mismatch(es) in the report, "
            f"all covered by {args.skip_list}"
        )
        return 0
    if not args.dry_run and not args.repo:
        parser.error("--repo or GITHUB_REPOSITORY is required to file issues")
    for m in todo:
        title = issue_title(m)
        if args.dry_run:
            print(f"--- would file: {title}\n{issue_body(m, report, args.run_url)}")
            continue
        print(f"{title}: {file_mismatch(args.repo, m, report, args.run_url, gh)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
