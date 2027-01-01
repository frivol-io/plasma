"""Run the official ADBC validation suite (adbc-drivers/validation) against libplasma_adbc.

Builds the driver, runs the suite's pytest modules on tests/adbc through adbc_driver_manager,
and checks every collected test's outcome against the checked-in expectations file
tests/adbc/expectations.list:

- a test expected to pass that fails (or skips) is a regression and fails this script;
- a test expected to fail/skip that passes is newly passing: it fails this script too, with
  a message to regenerate the expectations file, so the improvement gets noticed;
- tests missing from or stale in the expectations file also fail, keeping the file exact.

Run it through the just recipe (which supplies the pinned suite via uv --with):

    just adbc-validation-suite              # check against expectations.list
    just adbc-validation-suite -- --update  # regenerate expectations.list from a run

Equivalent direct invocation (the pin lives in the justfile):

    uv run --no-project --python 3.13 \
      --with adbc-driver-manager --with pyarrow --with pytest \
      --with "adbc-drivers-validation @ git+https://github.com/adbc-drivers/validation@<pin>" \
      python scripts/adbc_validation_suite.py
"""

import argparse
import os
import pathlib
import subprocess
import sys
import tempfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SUFFIX = "dylib" if sys.platform == "darwin" else "so"
DRIVER = ROOT / "build" / f"libplasma_adbc.{SUFFIX}"
TESTS = ROOT / "tests" / "adbc"
EXPECTATIONS = TESTS / "expectations.list"
STATUSES = ("pass", "fail", "skip")
REASON_MAX = 160

HEADER = [
    "# Expected outcome of every test the official ADBC validation suite (adbc-drivers/validation,",
    "# pinned in the justfile) runs against libplasma_adbc. One test per line:",
    "#   <pytest nodeid> <pass|fail|skip> # <why>",
    "# Regenerate after a driver change or a suite bump with: just adbc-validation-suite -- --update",
    "# A test that newly passes, or one that is no longer collected, fails CI until the file is",
    "# regenerated, so this list always mirrors reality.",
]


def build() -> None:
    DRIVER.parent.mkdir(exist_ok=True)
    subprocess.run(
        ["blood", "build", "plasma.adbc", "--emit", "cdylib", "-o", str(DRIVER)],
        cwd=ROOT,
        check=True,
    )


def short_reason(text: str) -> str:
    text = " ".join(text.split())
    if len(text) > REASON_MAX:
        text = text[:REASON_MAX] + "..."
    return text


class Collector:
    """Record the raw outcome of every collected test, ignoring xfail bookkeeping."""

    def __init__(self) -> None:
        self.results: dict[str, tuple[str, str]] = {}

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(self, item, call):
        report = yield
        if call.when == "call":
            if call.excinfo is None:
                status = "pass"
            elif isinstance(call.excinfo.value, pytest.skip.Exception):
                status = "skip"
            else:
                status = "fail"
            self.results[item.nodeid] = (status, self._reason(call, report))
        elif call.when == "setup":
            if call.excinfo is not None and not isinstance(
                call.excinfo.value, pytest.skip.Exception
            ):
                self.results[item.nodeid] = ("fail", self._reason(call, report))
            elif report.outcome == "skipped" and item.nodeid not in self.results:
                self.results[item.nodeid] = ("skip", self._reason(call, report))
        return report

    @staticmethod
    def _reason(call, report) -> str:
        if call.excinfo is not None:
            text = str(call.excinfo.value) or type(call.excinfo.value).__name__
        else:
            longrepr = report.longrepr
            if longrepr is None:
                return ""
            text = (
                longrepr[2]
                if isinstance(longrepr, tuple) and len(longrepr) > 2
                else str(longrepr)
            )
        return short_reason(text)


def load_expectations(path: pathlib.Path) -> dict[str, tuple[str, str]]:
    entries: dict[str, tuple[str, str]] = {}
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, rest = line.split(None, 1)
        status, _, reason = rest.partition("#")
        status = status.strip()
        if status not in STATUSES:
            raise SystemExit(
                f"{path}:{lineno}: unknown status {status!r} (want one of {STATUSES})"
            )
        entries[key] = (status, reason.strip())
    return entries


def write_expectations(
    path: pathlib.Path,
    results: dict[str, tuple[str, str]],
    old: dict[str, tuple[str, str]],
) -> None:
    lines = list(HEADER)
    for nodeid in sorted(results):
        status, reason = results[nodeid]
        old_status, old_reason = old.get(nodeid, ("", ""))
        if old_status == status and old_reason:
            reason = old_reason
        lines.append(f"{nodeid} {status}" + (f" # {reason}" if reason else ""))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--update",
        action="store_true",
        help="rewrite tests/adbc/expectations.list from this run instead of checking it",
    )
    args = parser.parse_args()

    build()

    collector = Collector()
    with tempfile.TemporaryDirectory(prefix="plasma-adbc-validation-") as tmp:
        os.environ["PLASMA_ADBC_DRIVER"] = str(DRIVER.resolve())
        os.environ["PLASMA_ADBC_URI"] = tmp
        # Normalize the suite's noci fixture to its CI behaviour so local runs and CI agree.
        os.environ["CI"] = "1"
        rc = pytest.main(
            [
                str(TESTS),
                "-o",
                "addopts=",
                "-p",
                "no:cacheprovider",
                "-q",
                "--tb=line",
            ],
            plugins=[collector],
        )
    if rc not in (0, 1):
        print(f"pytest itself failed with exit code {rc}", file=sys.stderr)
        return 2

    results = collector.results
    old = load_expectations(EXPECTATIONS) if EXPECTATIONS.exists() else {}

    counts = {status: sum(1 for s, _ in results.values() if s == status) for status in STATUSES}
    print(
        f"\n{len(results)} tests collected: "
        f"{counts['pass']} pass, {counts['fail']} fail, {counts['skip']} skip"
    )

    if args.update:
        write_expectations(EXPECTATIONS, results, old)
        changed = sum(
            1 for nodeid, (status, _) in results.items() if old.get(nodeid, ("", ""))[0] != status
        )
        stale = sum(1 for nodeid in old if nodeid not in results)
        print(f"wrote {EXPECTATIONS} ({changed} changed, {stale} removed)")
        return 0

    regressions, newly_passing, other, missing, stale = [], [], [], [], []
    for nodeid, (actual, reason) in sorted(results.items()):
        expected = old.get(nodeid)
        if expected is None:
            missing.append(nodeid)
        elif expected[0] != actual:
            if expected[0] == "pass":
                regressions.append((nodeid, actual, expected[1], reason))
            elif actual == "pass":
                newly_passing.append((nodeid, expected[0], expected[1]))
            else:
                other.append((nodeid, expected[0], actual, expected[1], reason))
    for nodeid in sorted(old):
        if nodeid not in results:
            stale.append(nodeid)

    for title, rows in (
        ("REGRESSIONS (expected pass, did not pass)", regressions),
        ("NEWLY PASSING (expected fail/skip, passed)", newly_passing),
        ("CHANGED OUTCOME (fail <-> skip)", other),
        ("NOT IN EXPECTATIONS (new tests)", missing),
        ("STALE (no longer collected)", stale),
    ):
        if not rows:
            continue
        print(f"\n{title}: {len(rows)}")
        for row in rows:
            print("  " + " | ".join(str(part) for part in row))

    if regressions or newly_passing or other or missing or stale:
        print(
            "\nExpectations mismatch. If this change is intended, regenerate with: "
            "just adbc-validation-suite -- --update"
        )
        return 1
    print("\nAll tests match tests/adbc/expectations.list.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
