"""Reference-engine worker for differential testing.

``harness.py`` runs this script in a subprocess through ``uv run --with <pkg>``, so the
reference engine does not have to be a dependency of the project environment:

    uv run --with duckdb python tests/differential/reference_worker.py --engine duckdb

It reads one JSON request per line on stdin and writes one JSON response per line on
stdout. Requests: ``ping``, ``reset``, ``register`` (a table as base64 Arrow IPC),
``unregister``, ``query`` (SQL text) and ``close``. Query responses carry the column
names and the rows with every value encoded by :func:`wire.encode_value`, so the harness
can compare them type-aware against Plasma's rows. An engine that raises answers
``{"ok": false, "error": ...}``, which the harness reads as "this engine errors on this
query". To add an engine, add a class below and a package name to :data:`ENGINE_PACKAGES`.
"""

from __future__ import annotations

import argparse
import json
import sys

import wire

ENGINE_PACKAGES = {"duckdb": "duckdb==2.0.1"}


class DuckDBEngine:
    """DuckDB in memory; tables are registered Arrow tables, so input data is identical."""

    def __init__(self) -> None:
        import duckdb

        self.duckdb = duckdb
        self.con = duckdb.connect(":memory:")

    def version(self) -> str:
        return self.duckdb.__version__

    def reset(self) -> None:
        self.con.close()
        self.con = self.duckdb.connect(":memory:")

    def register(self, name: str, table) -> None:
        try:
            self.con.unregister(name)
        except Exception:
            pass
        self.con.register(name, table)

    def unregister(self, name: str) -> None:
        try:
            self.con.unregister(name)
        except Exception:
            pass

    def query(self, sql: str) -> tuple[list[str], list[list]]:
        cur = self.con.execute(sql)
        if cur.description is None:
            return [], []
        columns = [d[0] for d in cur.description]
        rows = [[wire.encode_value(v) for v in row] for row in cur.fetchall()]
        return columns, rows


def make_engine(name: str):
    """Build the engine called ``name``; raises SystemExit for an unknown name."""
    if name == "duckdb":
        return DuckDBEngine()
    raise SystemExit(f"unknown engine {name!r}; known engines: {sorted(ENGINE_PACKAGES)}")


def serve(engine, requests, responses) -> None:
    """Answer JSON-line requests from ``requests`` with JSON-line responses.

    >>> import io
    >>> class Fake:
    ...     name = "fake"
    ...     def version(self): return "0"
    ...     def register(self, name, table): pass
    ...     def query(self, sql): return ["x"], [wire.encode_row((1,))]
    >>> out = io.StringIO()
    >>> serve(Fake(), iter(['{"op": "ping"}', '{"op": "query", "sql": "SELECT 1"}']), out)
    >>> [json.loads(l) for l in out.getvalue().splitlines()]
    [{'ok': True, 'engine': 'fake', 'version': '0'}, {'ok': True, 'columns': ['x'], 'rows': [[['int', '1']]]}]
    """
    for line in requests:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        op = req.get("op")
        try:
            if op == "ping":
                resp = {"ok": True, "engine": getattr(engine, "name", "engine"), "version": engine.version()}
            elif op == "reset":
                engine.reset()
                resp = {"ok": True}
            elif op == "register":
                engine.register(req["name"], wire.table_from_b64(req["arrow"]))
                resp = {"ok": True}
            elif op == "unregister":
                engine.unregister(req["name"])
                resp = {"ok": True}
            elif op == "query":
                columns, rows = engine.query(req["sql"])
                resp = {"ok": True, "columns": columns, "rows": rows}
            elif op == "close":
                resp = {"ok": True}
                responses.write(json.dumps(resp) + "\n")
                responses.flush()
                return
            else:
                resp = {"ok": False, "error": f"unknown op {op!r}"}
        except Exception as e:
            resp = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        responses.write(json.dumps(resp) + "\n")
        responses.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", default="duckdb", choices=sorted(ENGINE_PACKAGES), help="reference engine to serve")
    args = parser.parse_args(argv)
    engine = make_engine(args.engine)
    engine.name = args.engine
    serve(engine, sys.stdin, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
