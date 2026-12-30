"""Differential test harness: run the same queries on Plasma and a reference engine.

The corpus is the sqllogictest files (parsed with ``tests/sqllogictest/runner.py``) plus a
seeded generated query set (``generated.py``), each run against Plasma through
``plasma.sql`` and against a reference engine — DuckDB by default, launched through
``uv run --with duckdb`` (see ``reference_worker.py``) so it needs no project dependency.
Statements (CREATE/INSERT/…) are emulated once by the sqllogictest runner's catalog and
the resulting Arrow tables are registered in the reference engine, so both engines see
identical input data; only query results are compared, order-insensitively and
type-aware (``wire.compare_rows``). Run it with::

    uv run python tests/differential/harness.py                      # default corpus, duckdb
    uv run python tests/differential/harness.py tests/sqllogictest      # the whole slt corpus
    uv run python tests/differential/harness.py --minimize --json out.json

Every mismatch is printed with its source, the SQL, and both engines' results (or errors);
``--minimize`` shrinks each failing query while the mismatch persists. The exit status is
1 when any case mismatches, 2 when the reference engine is unavailable. Records that
are known to differ go in ``skip.list`` next to this file, keyed by
``path/relative/to/the/repo:line`` or ``generated:query-name`` with a ``# reason``.

>>> classify_query([], [], None, [], [], None)
('agree', '')
>>> classify_query([], [], "boom", [], [], None)
('mismatch', 'plasma-error: boom')
>>> minimize_sql("SELECT 1 + 2 -- answer", lambda s: "+" in s and "2" in s)
'+ 2'
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import select
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SLT_DIR = HERE.parent / "sqllogictest"
SKIP_LIST = HERE / "skip.list"
SLT_SKIP_LIST = SLT_DIR / "skip.list"
DEFAULT_PATHS = [HERE / "corpus", SLT_DIR / "smoke"] + sorted(SLT_DIR.glob("*.test"))

import wire  # noqa: E402
import reference_worker  # noqa: E402

_spec = importlib.util.spec_from_file_location("slt_runner", SLT_DIR / "runner.py")
slt = importlib.util.module_from_spec(_spec)
sys.modules["slt_runner"] = slt
_spec.loader.exec_module(slt)

ENGINE_CHOICES = sorted(reference_worker.ENGINE_PACKAGES)


class ReferenceUnavailable(Exception):
    """The reference engine can neither be imported nor fetched with ``uv --with``."""


# --- the Plasma side: SELECT through plasma.sql plus the emulated slt catalog ---


class PlasmaSide:
    """One catalog of emulated tables; queries run through ``plasma.sql``.

    ``query`` never raises: engine errors come back as the third element so a
    failing query is a result like any other. ``reference_sql`` is the same SQL
    the reference engine should run (comments stripped, views expanded).
    """

    def __init__(self) -> None:
        self.session = slt.PlasmaSession()

    def statement(self, sql: str) -> None:
        self.session.execute_statement(sql)

    def query(self, sql: str) -> tuple[list[str], list[list], str | None]:
        try:
            rows, columns = self.session.execute_query_named(sql)
            return columns, [wire.encode_row(row) for row in rows], None
        except Exception as e:
            return [], [], f"{type(e).__name__}: {e}"

    def reference_sql(self, sql: str) -> str:
        return self.session._expand_views(slt._strip_comments(sql)).strip().rstrip(";")

    def tables(self) -> dict:
        return self.session._query_tables()


# --- the reference side: in-process when importable, else a `uv run --with` subprocess ---


class ReferenceSession:
    """A reference engine session speaking the ``reference_worker.py`` protocol.

    When the engine's package is importable in this process (for example under
    ``uv run --with duckdb pytest``) the engine runs in-process; otherwise a worker
    subprocess is spawned with ``uv run --with <pkg> python reference_worker.py``.
    """

    def __init__(self, engine: str = "duckdb", query_timeout: float = 60.0, spawn_timeout: float = 45.0) -> None:
        if engine not in reference_worker.ENGINE_PACKAGES:
            raise ReferenceUnavailable(f"unknown engine {engine!r}; known: {ENGINE_CHOICES}")
        self.engine = engine
        self.query_timeout = query_timeout
        self.version: str | None = None
        self._engine = None
        self._proc: subprocess.Popen | None = None
        self._stderr = None
        module = engine
        if importlib.util.find_spec(module) is not None:
            self._engine = reference_worker.make_engine(engine)
            self.version = self._engine.version()
            return
        uv = shutil.which("uv")
        spec = reference_worker.ENGINE_PACKAGES[engine]
        if uv is None:
            raise ReferenceUnavailable(f"{module!r} is not importable and there is no uv on PATH to fetch {spec!r} with --with")
        cmd = [uv, "run", "--with", spec, "python", str(HERE / "reference_worker.py"), "--engine", engine]
        self._stderr = tempfile.TemporaryFile(mode="w+")
        self._proc = subprocess.Popen(
            cmd, cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._stderr, text=True, bufsize=1
        )
        info = self._request({"op": "ping"}, spawn_timeout)
        if info is None or not info.get("ok"):
            tail = self._stderr_tail()
            self.close()
            raise ReferenceUnavailable(
                f"could not start the {engine!r} reference worker via {spec!r} within {spawn_timeout}s" + (f": {tail}" if tail else "")
            )
        self.version = info.get("version", "?")

    def _stderr_tail(self, limit: int = 400) -> str:
        if self._stderr is None:
            return ""
        try:
            self._stderr.seek(0)
            return self._stderr.read().strip()[-limit:]
        except Exception:
            return ""

    def _request(self, req: dict, timeout: float) -> dict | None:
        if self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
            return None
        deadline = time.monotonic() + timeout
        self._proc.stdin.write(json.dumps(req) + "\n")
        self._proc.stdin.flush()
        fd = self._proc.stdout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                return None
            line = fd.readline()
            if line == "":
                return None
            return json.loads(line)

    def register(self, name: str, arrow_b64: str) -> None:
        if self._engine is not None:
            self._engine.register(name, wire.table_from_b64(arrow_b64))
            return
        resp = self._request({"op": "register", "name": name, "arrow": arrow_b64}, self.query_timeout)
        if resp is None or not resp.get("ok"):
            raise ReferenceUnavailable(f"registering table {name!r} failed: {resp}")

    def query(self, sql: str) -> tuple[list[str], list[list], str | None]:
        if self._engine is not None:
            try:
                columns, rows = self._engine.query(sql)
                return columns, rows, None
            except Exception as e:
                return [], [], f"{type(e).__name__}: {e}"
        resp = self._request({"op": "query", "sql": sql}, self.query_timeout)
        if resp is None:
            raise ReferenceUnavailable(f"the {self.engine!r} worker died or timed out on: {' '.join(sql.split())[:80]}")
        if not resp.get("ok"):
            return [], [], resp.get("error", "unknown error")
        return resp.get("columns", []), resp.get("rows", []), None

    def close(self) -> None:
        if self._proc is not None:
            try:
                self._request({"op": "close"}, 5.0)
            except Exception:
                pass
            try:
                if self._proc.stdin is not None:
                    self._proc.stdin.close()
            except Exception:
                pass
            try:
                self._proc.wait(timeout=5)
            except Exception:
                self._proc.kill()
                self._proc.wait()
            self._proc = None
        if self._stderr is not None:
            try:
                self._stderr.close()
            except Exception:
                pass
            self._stderr = None
        self._engine = None


def engine_available(engine: str = "duckdb", spawn_timeout: float = 45.0) -> bool:
    """Whether the reference engine can run here: importable or fetchable with ``uv --with``.

    >>> engine_available("no-such-engine-xyz")
    False
    """
    try:
        session = ReferenceSession(engine, spawn_timeout=spawn_timeout)
    except ReferenceUnavailable:
        return False
    session.close()
    return True


def sync_tables(reference: ReferenceSession, plasma: PlasmaSide, cache: dict[str, str]) -> None:
    """Push Plasma's emulated catalog to the reference engine, re-registering changed tables.

    The cache maps table name to the base64 Arrow IPC already registered, so unchanged
    tables are not re-sent before every query.
    """
    for name, table in plasma.tables().items():
        arrow = wire.table_to_b64(table)
        if cache.get(name) != arrow:
            reference.register(name, arrow)
            cache[name] = arrow


# --- comparison ---


def classify_query(
    cols_p: list, rows_p: list, err_p: str | None, cols_r: list, rows_r: list, err_r: str | None
) -> tuple[str, str]:
    """Map one query's outcomes on both engines to ``("agree", detail)`` or ``("mismatch", detail)``.

    >>> classify_query(["a"], [[wire.encode_value(1)]], None, ["a"], [[wire.encode_value(1.0)]], None)
    ('agree', '')
    >>> classify_query([], [], None, ["a"], [], "no such table")
    ('mismatch', 'reference-error: no such table')
    >>> classify_query(["a", "b"], [], None, ["a"], [], None)
    ('mismatch', "column count differs: plasma 2 (['a', 'b']) vs reference 1 (['a'])")
    """
    if err_p and err_r:
        return "agree", "both engines error"
    if err_p:
        return "mismatch", f"plasma-error: {err_p}"
    if err_r:
        return "mismatch", f"reference-error: {err_r}"
    if len(cols_p) != len(cols_r):
        return "mismatch", f"column count differs: plasma {len(cols_p)} ({cols_p}) vs reference {len(cols_r)} ({cols_r})"
    detail = wire.compare_rows(rows_p, rows_r)
    if detail is None:
        return "agree", ""
    return "mismatch", f"result: {detail}"


def minimize_sql(sql: str, still_mismatches, max_steps: int = 128) -> str:
    """Shrink ``sql`` by dropping lines then tokens while ``still_mismatches`` stays true.

    Greedy and deterministic, so the same failing query always minimizes to the same
    reproduction. A judge that raises counts as "no longer mismatched", which stops the
    loop instead of looping forever on a dead engine.

    >>> minimize_sql("SELECT a\\nFROM t\\nWHERE x = 1\\n", lambda s: "x = 1" in s)
    'x = 1'
    """

    def judge(text: str) -> bool:
        try:
            return bool(still_mismatches(text))
        except Exception:
            return False

    steps = 0
    lines = sql.splitlines() or [sql]
    changed = True
    while changed and steps < max_steps:
        changed = False
        for i in range(len(lines)):
            cand = lines[:i] + lines[i + 1 :]
            if cand and judge("\n".join(cand)):
                lines = cand
                changed = True
                steps += 1
                break
    tokens = "\n".join(lines).split()
    changed = True
    while changed and steps < max_steps:
        changed = False
        for i in range(len(tokens)):
            cand = tokens[:i] + tokens[i + 1 :]
            if cand and judge(" ".join(cand)):
                tokens = cand
                changed = True
                steps += 1
                break
    return " ".join(tokens)


# --- cases and reports ---


@dataclass
class CaseResult:
    source: str  # "path:line" relative to the repo root, or "generated:name"
    kind: str  # "query", "statement" or "skip-control"
    sql: str
    status: str  # "agree", "mismatch" or "skip"
    detail: str = ""
    plasma_error: str | None = None
    reference_error: str | None = None
    plasma_columns: list = field(default_factory=list)
    reference_columns: list = field(default_factory=list)
    plasma_rows: list = field(default_factory=list)
    reference_rows: list = field(default_factory=list)
    minimized: str = ""


@dataclass
class Report:
    engine: str = ""
    engine_version: str = ""
    results: list[CaseResult] = field(default_factory=list)

    @property
    def agreed(self) -> int:
        return sum(1 for r in self.results if r.status == "agree")

    @property
    def mismatches(self) -> list[CaseResult]:
        return [r for r in self.results if r.status == "mismatch"]

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.status == "skip")


def _skip_condition_applies(rec, engine_name: str) -> bool:
    condition = rec.condition
    negate = condition.startswith("!")
    match = condition.lstrip("!").lower() == engine_name
    if negate:
        match = not match
    return (rec.kind == "skipif" and match) or (rec.kind == "onlyif" and not match)


def run_slt_file(
    path: Path,
    rel: str,
    reference,
    skips: dict[str, str],
    report: Report,
    minimize: bool = False,
    plasma=None,
) -> None:
    """Run one .test file: statements build Plasma's catalog, queries are compared.

    ``plasma`` defaults to a real :class:`PlasmaSide`; tests pass a fake with the same
    ``statement``/``query``/``reference_sql``/``tables`` surface.
    """
    if plasma is None:
        plasma = PlasmaSide()
    cache: dict[str, str] = {}
    pending_skip = False
    halted = False
    for rec in slt.run_file(path):
        if halted:
            report.results.append(CaseResult(f"{rel}:{rec.line}", rec.kind, rec.sql, "skip", "after halt"))
            continue
        if rec.kind in {"skipif", "onlyif"}:
            pending_skip = pending_skip or _skip_condition_applies(rec, slt.ENGINE_NAME)
            continue
        if rec.kind == "hash-threshold":
            continue
        if rec.kind == "halt":
            halted = True
            continue
        source = f"{rel}:{rec.line}"
        reason = skip_reason_for(source, rel, skips)
        if reason is not None:
            report.results.append(CaseResult(source, rec.kind, rec.sql, "skip", reason))
            continue
        if pending_skip:
            pending_skip = False
            report.results.append(CaseResult(source, rec.kind, rec.sql, "skip", f"{rec.kind}if condition"))
            continue
        if rec.kind == "statement":
            try:
                plasma.statement(rec.sql)
                err = None
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
            if rec.expect_error:
                status = "agree" if err else "mismatch"
                detail = "" if err else "plasma accepted a 'statement error' record"
            else:
                status = "mismatch" if err else "agree"
                detail = f"statement-error: {err}" if err else ""
            report.results.append(CaseResult(source, "statement", rec.sql, status, detail, plasma_error=err))
            continue
        cols_p, rows_p, err_p = plasma.query(rec.sql)
        sync_tables(reference, plasma, cache)
        cols_r, rows_r, err_r = reference.query(plasma.reference_sql(rec.sql))
        status, detail = classify_query(cols_p, rows_p, err_p, cols_r, rows_r, err_r)
        result = CaseResult(
            source,
            "query",
            rec.sql,
            status,
            detail,
            plasma_error=err_p,
            reference_error=err_r,
            plasma_columns=cols_p,
            reference_columns=cols_r,
            plasma_rows=rows_p,
            reference_rows=rows_r,
        )
        if status == "mismatch" and minimize:
            judge = _make_judge(plasma, reference, cache)
            result.minimized = minimize_sql(rec.sql, judge)
        report.results.append(result)


def _make_judge(plasma: PlasmaSide, reference: ReferenceSession, cache: dict[str, str]):
    def judge(sql: str) -> bool:
        _, rows_p, err_p = plasma.query(sql)
        sync_tables(reference, plasma, cache)
        _, rows_r, err_r = reference.query(plasma.reference_sql(sql))
        status, _ = classify_query([], rows_p, err_p, [], rows_r, err_r)
        return status == "mismatch"

    return judge


def run_generated(
    reference: ReferenceSession,
    skips: dict[str, str],
    report: Report,
    limit: int = -1,
    minimize: bool = False,
) -> None:
    """Register the generated dataset in both engines and run the generated queries."""
    import generated
    import pyarrow as pa

    plasma = PlasmaSide()
    types = {"int64": pa.int64(), "float64": pa.float64(), "string": pa.string()}
    tables = {}
    for name, rows in generated.dataset().items():
        fields = generated.SCHEMA[name]
        schema = pa.schema([(col, types[t]) for col, t in fields])
        tables[name] = pa.table(
            {col: pa.array([row[i] for row in rows], type=types[t]) for i, (col, t) in enumerate(fields)},
            schema=schema,
        )
    plasma.session.tables.update(tables)
    cache: dict[str, str] = {}
    sync_tables(reference, plasma, cache)
    all_queries = generated.queries()
    for name, sql in all_queries[: None if limit < 0 else limit]:
        source = f"generated:{name}"
        reason = skip_reason_for(source, "generated", skips)
        if reason is not None:
            report.results.append(CaseResult(source, "query", sql, "skip", reason))
            continue
        cols_p, rows_p, err_p = plasma.query(sql)
        cols_r, rows_r, err_r = reference.query(sql)
        status, detail = classify_query(cols_p, rows_p, err_p, cols_r, rows_r, err_r)
        result = CaseResult(
            source, "query", sql, status, detail,
            plasma_error=err_p, reference_error=err_r,
            plasma_columns=cols_p, reference_columns=cols_r,
            plasma_rows=rows_p, reference_rows=rows_r,
        )
        if status == "mismatch" and minimize:
            result.minimized = minimize_sql(sql, _make_judge(plasma, reference, cache))
        report.results.append(result)


def rel_to_root(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def collect_files(paths: list[Path]) -> list[Path]:
    """Expand paths to .test files: directories recursively, files as given.

    >>> [p.name for p in collect_files([HERE / "corpus"])]
    ['smoke.test']
    """
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted(p.rglob("*.test")))
        elif p.suffix == ".test":
            files.append(p)
    return sorted(set(files))


def skip_reason_for(source: str, rel: str, skips: dict[str, str]) -> str | None:
    """The skip reason for a case, or None; a skip-list entry ending in "/" covers a directory.

    >>> skip_reason_for("tests/a/b.test:12", "tests/a/b.test", {"tests/a/b.test:12": "known", "tests/a/": "dir"})
    'known'
    >>> skip_reason_for("tests/a/c.test:3", "tests/a/c.test", {"tests/a/": "dir"})
    'dir'
    >>> skip_reason_for("tests/a/c.test:3", "tests/a/c.test", {"tests/a/b.test": "file"}) is None
    True
    """
    if source in skips:
        return skips[source]
    if rel in skips:
        return skips[rel]
    for entry, reason in skips.items():
        if entry.endswith("/") and (rel + "/").startswith(entry):
            return reason
    return None


def load_skip_list(path: Path = SKIP_LIST) -> dict[str, str]:
    """Load a differential skip list: ``key # reason`` per line.

    Keys are paths relative to the repo root with an optional ``:line``, or
    ``generated:query-name``. The sqllogictest runner's own skip list is merged in
    (its paths are relative to ``tests/sqllogictest``).

    >>> import tempfile, pathlib
    >>> with tempfile.TemporaryDirectory() as d:
    ...     p = pathlib.Path(d) / "skip.list"
    ...     _ = p.write_text("tests/x/a.test:12 # duckdb lacks DISTINCT ON\\ngenerated:count_all # seeded\\n\\n# comment\\n")
    ...     load_skip_list(p)
    {'tests/x/a.test:12': 'duckdb lacks DISTINCT ON', 'generated:count_all': 'seeded'}
    """
    skips: dict[str, str] = {}

    def add(key: str, reason: str) -> None:
        if key and not key.startswith("#"):
            skips[key] = reason

    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, _, reason = line.partition("#")
            add(key.strip(), reason.strip())
    if SLT_SKIP_LIST.exists() and path == SKIP_LIST:
        for line in SLT_SKIP_LIST.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, _, reason = line.partition("#")
            key = key.strip()
            if key:
                add(f"tests/{SLT_DIR.name}/{key}", reason.strip())
    return skips


def run_all(
    paths: list[Path],
    engine: str = "duckdb",
    generated_limit: int = -1,
    minimize: bool = False,
    skips: dict[str, str] | None = None,
    spawn_timeout: float = 45.0,
    reference: ReferenceSession | None = None,
) -> Report:
    """Run every .test file under ``paths`` plus the generated corpus against both engines."""
    own = reference is None
    if own:
        reference = ReferenceSession(engine, spawn_timeout=spawn_timeout)
    assert reference is not None
    try:
        report = Report(engine=reference.engine, engine_version=reference.version or "")
        skip_map = load_skip_list() if skips is None else skips
        for path in collect_files(paths):
            run_slt_file(path, rel_to_root(path), reference, skip_map, report, minimize)
        run_generated(reference, skip_map, report, generated_limit, minimize)
    finally:
        if own:
            reference.close()
    return report


# --- reporting ---


def _result_block(label: str, error: str | None, rows: list) -> str:
    if error is not None:
        return f"{label}: ERROR {error}"
    return f"{label}: {len(rows)} rows\n{wire.format_rows(rows)}"


def print_report(report: Report, out=None) -> int:
    """Print per-file summaries and every mismatch with query and both results; return exit code."""
    if out is None:
        out = sys.stdout
    groups: dict[str, list[CaseResult]] = {}
    for r in report.results:
        groups.setdefault(r.source.split(":")[0], []).append(r)
    for group in sorted(groups):
        results = groups[group]
        agreed = sum(1 for r in results if r.status == "agree")
        mismatches = sum(1 for r in results if r.status == "mismatch")
        skipped = sum(1 for r in results if r.status == "skip")
        print(f"{group}: {len(results)} cases, {agreed} agree, {mismatches} mismatch, {skipped} skip", file=out)
        for r in results:
            if r.status != "mismatch":
                continue
            sql = " ".join(r.sql.split())[:120]
            print(f"  MISMATCH {r.source} [{r.kind}] {r.detail}", file=out)
            print(f"    sql: {sql}", file=out)
            print("    " + _result_block("plasma", r.plasma_error, r.plasma_rows).replace("\n", "\n    "), file=out)
            print("    " + _result_block("reference", r.reference_error, r.reference_rows).replace("\n", "\n    "), file=out)
            if r.minimized:
                print(f"    minimized: {' '.join(r.minimized.split())[:120]}", file=out)
    mismatches = report.mismatches
    total = len(report.results)
    print(
        f"total: {total} cases, {report.agreed} agree, {len(mismatches)} mismatch, {report.skipped} skip "
        f"(plasma vs {report.engine} {report.engine_version})",
        file=out,
    )
    return 1 if mismatches else 0


def write_json(report: Report, path: Path) -> None:
    """Write the mismatches as JSON, for a nightly job that files them as issues."""
    payload = {
        "engine": report.engine,
        "engine_version": report.engine_version,
        "counts": {"total": len(report.results), "agree": report.agreed, "mismatch": len(report.mismatches), "skip": report.skipped},
        "mismatches": [
            {
                "source": r.source,
                "kind": r.kind,
                "sql": r.sql,
                "detail": r.detail,
                "minimized": r.minimized,
                "plasma": {"error": r.plasma_error, "columns": r.plasma_columns, "rows": r.plasma_rows},
                "reference": {"error": r.reference_error, "columns": r.reference_columns, "rows": r.reference_rows},
            }
            for r in report.mismatches
        ],
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="*", type=Path, default=DEFAULT_PATHS, help=".test files or directories (default: corpus/, slt smoke/ and the top-level slt files)")
    parser.add_argument("--engine", default="duckdb", choices=ENGINE_CHOICES, help="reference engine (default: duckdb)")
    parser.add_argument("--generated", type=int, default=-1, metavar="N", help="run only the first N generated queries (-1 = all, default)")
    parser.add_argument("--minimize", action="store_true", help="shrink each failing query while the mismatch persists")
    parser.add_argument("--json", type=Path, default=None, help="write the mismatches as JSON to this path")
    parser.add_argument("--skip-list", type=Path, default=SKIP_LIST, help="file with known-differing records and reasons")
    parser.add_argument("--spawn-timeout", type=float, default=45.0, help="seconds to wait for the reference worker to start")
    args = parser.parse_args(argv[1:])
    try:
        report = run_all(
            args.paths,
            engine=args.engine,
            generated_limit=args.generated,
            minimize=args.minimize,
            skips=load_skip_list(args.skip_list),
            spawn_timeout=args.spawn_timeout,
        )
    except ReferenceUnavailable as e:
        print(f"reference engine unavailable: {e}", file=sys.stderr)
        return 2
    code = print_report(report)
    if args.json is not None:
        write_json(report, args.json)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
