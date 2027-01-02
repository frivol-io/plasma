"""Parser and runner for sqllogictest files (https://sqlite.org/sqllogictest/doc/trunk/about.wiki).

``parse`` turns a ``.test`` file into records; ``run_file`` executes the records of one
file against a session (by default :class:`PlasmaSession`, which runs the SQL through
``plasma.sql`` with an emulated in-memory catalog, because Plasma only supports SELECT)
and reports pass/fail/skip per record. Run it with::

    uv run python tests/sqllogictest/runner.py [paths ...]

Paths default to this directory; every ``*.test`` below them runs unless it is listed
in ``skip.list``. The exit status is 1 when any record fails.

Value formatting and comparison follow the reference harness (src/sqllogictest.c of the
sqllogictest repository): NULL prints as ``NULL``, ``I`` columns print as a 32-bit
integer, ``R`` columns as ``%.3f``, ``T`` columns as text with control characters
replaced by ``@`` and the empty string as ``(empty)``, and ``B`` (blob) columns as
``X'`` + uppercase hex + ``'``. Column types are given as a type string of letters
(``T``/``I``/``R``/``B``) or full words (``text``/``integer``/``real``/``blob``), e.g.
``query IT rowsort`` or ``query integer text rowsort``. Sort modes are ``nosort``,
``rowsort`` and ``valuesort``.

>>> [(r.kind, r.sql) for r in parse("query I rowsort\\nSELECT 1\\n----\\n1\\n")]
[('query', 'SELECT 1')]
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

SORT_MODES = {"nosort", "rowsort", "valuesort"}
TYPE_LETTERS = set("TIRB")
TYPE_WORDS = {"text": "T", "integer": "I", "real": "R", "blob": "B"}


def type_token(token: str) -> str | None:
    """One column type of a query's type string: a letter run or a full word.

    >>> type_token("IT")
    'IT'
    >>> type_token("text")
    'T'
    >>> type_token("Integer")
    'I'
    >>> type_token("blob")
    'B'
    >>> type_token("rowsort") is None
    True
    """
    word = TYPE_WORDS.get(token.lower())
    if word is not None:
        return word
    if token and set(token.upper()) <= TYPE_LETTERS:
        return token.upper()
    return None
HERE = Path(__file__).resolve().parent
SKIP_LIST = HERE / "skip.list"
HASH_LINE = re.compile(r"^(\d+) values hashing to ([0-9a-f]{32})$")
ENGINE_NAME = "plasma"


class ParseError(Exception):
    pass


class Unsupported(Exception):
    """A statement the session cannot emulate (DDL/DML Plasma does not support)."""


@dataclass
class Record:
    kind: str
    line: int
    sql: str
    expect_error: bool = False
    types: str = ""
    sort: str = "nosort"
    expected: list[str] = field(default_factory=list)
    condition: str = ""
    value: int = 0
    label: str = ""


def parse(text: str, name: str = "<string>") -> list[Record]:
    """Parse sqllogictest text into records; raise :class:`ParseError` on bad input.

    >>> [r.kind for r in parse("skipif mysql\\nonlyif plasma\\nstatement ok\\nSELECT 1\\n")]
    ['skipif', 'onlyif', 'statement']
    >>> parse("halt\\n")[0].kind
    'halt'
    >>> parse("query integer text rowsort\\nSELECT 1, 'a'\\n----\\n1\\na\\n")[0].types
    'IT'
    """
    records: list[Record] = []
    text = text.replace("\r\n", "\n")
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i].strip()
        lineno = i + 1
        if not raw or raw.startswith("#"):
            i += 1
            continue
        words = raw.split()
        head = words[0]
        if head in {"skipif", "onlyif"}:
            if len(words) < 2:
                raise ParseError(f"{name}:{lineno}: {head} needs a database name")
            records.append(Record(head, lineno, "", condition=words[1]))
            i += 1
            continue
        if head == "hash-threshold":
            if len(words) < 2 or not words[1].isdigit():
                raise ParseError(f"{name}:{lineno}: hash-threshold needs a number")
            records.append(Record(head, lineno, "", value=int(words[1])))
            i += 1
            continue
        if head == "halt":
            records.append(Record(head, lineno, ""))
            i += 1
            continue
        if head in {"mode", "loop", "endloop", "control"}:
            i += 1
            continue
        if head == "statement":
            if len(words) < 2 or words[1] not in {"ok", "error"}:
                raise ParseError(f"{name}:{lineno}: expected 'statement ok' or 'statement error'")
            sql, i = _read_block(lines, i + 1)
            if not sql:
                raise ParseError(f"{name}:{lineno}: statement has no SQL")
            records.append(Record("statement", lineno, sql, expect_error=words[1] == "error"))
            continue
        if head == "query":
            if len(words) < 2:
                raise ParseError(f"{name}:{lineno}: query needs a type string such as 'I' or 'IT'")
            if words[1] == "error":
                sql, i = _read_block(lines, i + 1)
                records.append(Record("query", lineno, sql, expect_error=True))
                continue
            types_parts: list[str] = []
            j = 1
            while j < len(words) and (t := type_token(words[j])) is not None:
                types_parts.append(t)
                j += 1
            if not types_parts:
                raise ParseError(f"{name}:{lineno}: query needs a type string such as 'I', 'IT' or 'integer text'")
            types = "".join(types_parts)
            sort = words[j] if j < len(words) else "nosort"
            if sort not in SORT_MODES:
                raise ParseError(f"{name}:{lineno}: unknown sort mode {sort!r}")
            label = " ".join(words[j + 1 :])
            sql_lines: list[str] = []
            i += 1
            while i < len(lines) and lines[i].strip() != "----":
                if not lines[i].strip():
                    raise ParseError(f"{name}:{lineno}: query is missing the '----' separator")
                sql_lines.append(lines[i])
                i += 1
            if i >= len(lines):
                raise ParseError(f"{name}:{lineno}: query is missing the '----' separator")
            expected, i = _read_block(lines, i + 1, join=False)
            records.append(
                Record("query", lineno, "\n".join(sql_lines), types=types, sort=sort, expected=expected, label=label)
            )
            continue
        raise ParseError(f"{name}:{lineno}: unknown record type {head!r}")
    return records


def _read_block(lines: list[str], i: int, join: bool = True):
    block: list[str] = []
    while i < len(lines) and lines[i].strip():
        block.append(lines[i])
        i += 1
    return ("\n".join(block) if join else block), i


def run_file(path: Path) -> list[Record]:
    return parse(path.read_text(encoding="utf-8"), str(path))


# --- value formatting and comparison ---
#
# Two profiles: "sqlite" matches the reference harness that generated the vendored
# files in sqlite/ (NULL -> "NULL", I -> 32-bit %d, R -> "%.3f", T -> text with the
# empty string as "(empty)" and control characters as "@"); "plasma" is the looser
# convention of Plasma's own .test files (I -> full 64-bit, R -> %!.15g, T as-is).


def profile_for(rel_path: str) -> str:
    """The formatting profile of a .test file, by where it lives.

    >>> profile_for("sqlite/test/select1.test")
    'sqlite'
    >>> profile_for("smoke/basic.test")
    'plasma'
    """
    return "sqlite" if rel_path.startswith("sqlite/") else "plasma"


def format_value(value, type_char: str, profile: str = "sqlite") -> str:
    """Format one result value the way the harness of its suite prints it.

    >>> format_value(None, "I")
    'NULL'
    >>> format_value(3.14159, "R")
    '3.142'
    >>> format_value(2.0, "T")
    '2.0'
    >>> format_value("", "T")
    '(empty)'
    >>> format_value(3.14159, "R", "plasma")
    '3.14159'
    >>> format_value(bytes.fromhex("dead"), "B")
    "X'DEAD'"
    """
    if value is None:
        return "NULL"
    if type_char == "I":
        if profile == "sqlite":
            return str(_int32(value))
        try:
            return str(int(value))
        except (TypeError, ValueError):
            return "0"
    if type_char == "R":
        x = _as_float(value)
        return f"{x:.3f}" if profile == "sqlite" else _real_text(x)
    if type_char == "B" and isinstance(value, (bytes, bytearray)):
        return "X'" + bytes(value).hex().upper() + "'"
    text = _as_text(value)
    if profile == "sqlite":
        if text == "":
            return "(empty)"
        return "".join(c if " " <= c <= "~" else "@" for c in text)
    return text


def _int32(value) -> int:
    try:
        n = int(_as_float(value)) if isinstance(value, (float,)) else int(value)
    except (TypeError, ValueError):
        return 0
    return ((n + 2**31) % 2**32) - 2**31


def _as_float(value) -> float:
    return float(value)


def _as_text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (float,)) or hasattr(value, "as_tuple"):
        return _real_text(float(value))
    if isinstance(value, bytes):
        return value.decode("latin-1")
    return str(value)


def _real_text(x: float) -> str:
    """SQLite's ``%!.15g``: 15 significant digits, always a decimal point or exponent."""
    if x != x:
        return "NaN"
    if x == float("inf"):
        return "Inf"
    if x == float("-inf"):
        return "-Inf"
    s = format(x, ".15g")
    if "e" in s:
        mantissa, exponent = s.split("e")
        if "." not in mantissa:
            mantissa += ".0"
        return f"{mantissa}e{exponent}"
    if "." not in s:
        s += ".0"
    return s


def result_hash(values: list[str]) -> str:
    """The hash line for sorted result values: ``N values hashing to <md5>``.

    >>> result_hash(["1", "a"])
    '2 values hashing to 86dec6795291dfba039215c78468337e'
    """
    digest = hashlib.md5()
    for v in values:
        digest.update(v.encode())
        digest.update(b"\n")
    return f"{len(values)} values hashing to {digest.hexdigest()}"


def sort_values(rows: list[tuple], types: str, sort: str, profile: str = "sqlite") -> list[str]:
    """Flatten rows to formatted strings in the order the harness compares them.

    >>> sort_values([(2, "b"), (1, "a")], "IT", "rowsort")
    ['1', 'a', '2', 'b']
    >>> sort_values([(2, "b"), (1, "a")], "IT", "valuesort")
    ['1', '2', 'a', 'b']
    """
    formatted = [[format_value(v, t, profile) for v, t in zip(row, types)] for row in rows]
    if sort == "rowsort":
        formatted.sort()
    elif sort == "valuesort":
        formatted = [[v] for v in sorted(v for row in formatted for v in row)]
    return [v for row in formatted for v in row]


def compare_query(rows: list[tuple], rec: Record, labels: dict[str, str], profile: str = "sqlite") -> str | None:
    """Compare query rows against the record's expected values; None when equal.

    ``labels`` maps a query's hash label to the md5 of its first result, so later
    queries with the same label and an empty expected block check the same hash.
    """
    ncol = len(rec.types)
    for row in rows:
        if len(row) != ncol:
            return f"wrong number of result columns: expected {ncol}, got {len(row)}"
    values = sort_values(rows, rec.types, rec.sort, profile)
    digest = hashlib.md5()
    for v in values:
        digest.update(v.encode())
        digest.update(b"\n")
    hexdigest = digest.hexdigest()
    if rec.label:
        previous = labels.get(rec.label)
        if previous is not None and previous != hexdigest:
            return f"label {rec.label!r} hashes to {hexdigest}, earlier result hashed to {previous}"
        labels[rec.label] = hexdigest
    if rec.label and not rec.expected:
        return None
    if len(rec.expected) == 1 and (m := HASH_LINE.match(rec.expected[0])):
        if int(m.group(1)) != len(values):
            return f"expected {m.group(1)} result values, got {len(values)}"
        if m.group(2) != hexdigest:
            return f"wrong result hash: expected {m.group(2)}, got {hexdigest}"
        return None
    if values != rec.expected:
        return _diff(rec.expected, values)
    return None


def _diff(expected: list[str], actual: list[str]) -> str:
    for i, (e, a) in enumerate(zip(expected, actual)):
        if e != a:
            return f"wrong result value {i}: expected [{e}], got [{a}]"
    if len(expected) != len(actual):
        return f"wrong number of result values: expected {len(expected)}, got {len(actual)}"
    return "wrong results"


# --- sessions: where the SQL actually runs ---


class Session:
    """A database session: statements change it, queries read from it."""

    name = ENGINE_NAME

    def execute_statement(self, sql: str) -> None:
        raise NotImplementedError

    def execute_query(self, sql: str) -> list[tuple]:
        raise NotImplementedError


@dataclass
class Outcome:
    line: int
    kind: str
    status: str  # "pass", "fail" or "skip"
    detail: str = ""
    sql: str = ""


@dataclass
class FileReport:
    path: str
    outcomes: list[Outcome] = field(default_factory=list)
    skip_reason: str = ""

    @property
    def passed(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "pass")

    @property
    def failed(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "fail")

    @property
    def skipped(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "skip")

    @property
    def total(self) -> int:
        return len(self.outcomes)


def execute_records(records: list[Record], session: Session, path: str = "<string>", profile: str | None = None) -> FileReport:
    """Run one file's records against ``session`` and report each record.

    ``skipif``/``onlyif`` conditions compare against the session's engine name, so
    ``onlyif sqlite`` skips a record for Plasma and ``skipif plasma`` would too.
    """
    if profile is None:
        profile = profile_for(path)
    report = FileReport(path)
    pending_skip = False
    halted = False
    labels: dict[str, str] = {}
    for rec in records:
        if halted:
            report.outcomes.append(Outcome(rec.line, rec.kind, "skip", "after halt"))
            continue
        if rec.kind in {"skipif", "onlyif"}:
            condition = rec.condition
            negate = condition.startswith("!")
            match = condition.lstrip("!").lower() == session.name
            if negate:
                match = not match
            if rec.kind == "skipif":
                pending_skip = pending_skip or match
            else:
                pending_skip = pending_skip or not match
            continue
        if rec.kind == "hash-threshold":
            continue
        if rec.kind == "halt":
            halted = True
            report.outcomes.append(Outcome(rec.line, "halt", "skip", "halt"))
            continue
        if pending_skip:
            pending_skip = False
            report.outcomes.append(Outcome(rec.line, rec.kind, "skip", f"{rec.kind}if condition"))
            continue
        status, detail = _run_record(session, rec, labels, profile)
        report.outcomes.append(Outcome(rec.line, rec.kind, status, detail, rec.sql))
    return report


def _run_record(session: Session, rec: Record, labels: dict[str, str], profile: str = "sqlite") -> tuple[str, str]:
    try:
        if rec.kind == "statement":
            session.execute_statement(rec.sql)
            if rec.expect_error:
                return "fail", "expected an error, but the statement succeeded"
            return "pass", ""
        rows = session.execute_query(rec.sql)
        if rec.expect_error:
            return "fail", "expected an error, but the query succeeded"
        detail = compare_query(rows, rec, labels, profile)
        return ("pass", "") if detail is None else ("fail", detail)
    except Unsupported as e:
        if rec.expect_error:
            return "pass", ""
        return "fail", f"unsupported: {e}"
    except Exception as e:
        if rec.expect_error:
            return "pass", ""
        return "fail", f"{type(e).__name__}: {e}"


# --- the Plasma session: SELECT-only engine plus an emulated catalog ---

_CREATE = re.compile(
    r"(?is)^CREATE\s+(?P<replace>OR\s+REPLACE\s+)?(?:(?:TEMP|TEMPORARY)\s+)?(?P<unique>UNIQUE\s+)?(?P<kind>TABLE|INDEX|VIEW|TRIGGER)\s+"
    r"(?:IF\s+NOT\s+EXISTS\s+)?(?P<name>[^\s(]+)\s*(?P<rest>.*)$"
)
_INSERT = re.compile(
    r"(?is)^(?:INSERT|REPLACE)\s+(?:OR\s+\w+\s+)?INTO\s+([^\s(]+)\s*(?:\(([^)]*)\))?\s*(VALUES|SELECT|WITH)\b\s*(.*)$"
)
_UPDATE = re.compile(r"(?is)^UPDATE\s+(?:OR\s+\w+\s+)?([^\s]+)\s+SET\s+(.*)$")
_DELETE = re.compile(r"(?is)^DELETE\s+FROM\s+([^\s]+)(?:\s+WHERE\s+(.*))?$")
_TABLE_CONSTRAINT = re.compile(r"(?i)^(PRIMARY|UNIQUE|CHECK|FOREIGN|CONSTRAINT)\b")


def _strip_comments(sql: str) -> str:
    return "\n".join(l for l in sql.splitlines() if not l.lstrip().startswith("#"))


def _split_top(text: str, sep: str = ",") -> list[str]:
    """Split on ``sep`` at paren depth 0, respecting single/double quotes."""
    parts, depth, quote, start = [], 0, "", 0
    for i, c in enumerate(text):
        if quote:
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return parts


def _find_where(text: str) -> tuple[str, str | None]:
    """Split ``SET ...``-style text at a top-level WHERE keyword."""
    depth, quote = 0, ""
    for m in re.finditer(r"(?i)\bWHERE\b|[( '')\"]", text):
        c = m.group(0)
        if quote:
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and c.lower() == "where":
            return text[: m.start()], text[m.end() :]
    return text, None


def _quote_name(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _arrow_type(sqltype: str, pa) -> object:
    """Map a SQLite column type to an Arrow type; unknown types become strings."""
    u = sqltype.upper()
    if "INT" in u:
        return pa.int64()
    if "CHAR" in u or "CLOB" in u or "TEXT" in u:
        return pa.string()
    if "BLOB" in u:
        return pa.binary()
    if "REAL" in u or "FLOA" in u or "DOUB" in u:
        return pa.float64()
    if "BOOL" in u:
        return pa.bool_()
    if "NUMERIC" in u or "DECIMAL" in u:
        return pa.float64()
    return pa.string()


def _unquote_name(name: str) -> str:
    name = name.strip()
    if len(name) >= 2 and name[0] == name[-1] and name[0] in "`\"[]":
        name = name[1:-1]
    return name.replace('""', '"').lower()


class PlasmaSession(Session):
    """Run records against Plasma with an emulated in-memory catalog.

    Plasma only supports SELECT, so CREATE TABLE/INSERT/UPDATE/DELETE/DROP and views
    are emulated in Python: tables live as ``pyarrow`` tables passed to ``plasma.sql``
    by name. Triggers, PRAGMAs and other statements raise :class:`Unsupported`.
    """

    def __init__(self) -> None:
        import pyarrow as pa

        self._pa = pa
        self.tables: dict[str, object] = {}
        self.columns: dict[str, list[str]] = {}
        self.schemas: dict[str, object] = {}
        self.views: dict[str, str] = {}
        self.indexes: dict[str, str] = {}  # index name -> table name

    def execute_statement(self, sql: str) -> None:
        sql = _strip_comments(sql).strip().rstrip(";").strip()
        verb = re.match(r"\w+", sql)
        verb = verb.group(0).upper() if verb else ""
        if verb == "CREATE":
            self._create(sql)
        elif verb in {"INSERT", "REPLACE"}:
            self._insert(sql)
        elif verb == "DROP":
            self._drop(sql)
        elif verb == "UPDATE":
            self._update(sql)
        elif verb == "DELETE":
            self._delete(sql)
        elif verb == "REINDEX":
            pass
        elif verb in {"SELECT", "WITH", "EXPLAIN", "VALUES", "TABLE"}:
            self.execute_query(sql)
        else:
            raise Unsupported(f"{verb} statements need a catalog Plasma does not have yet")

    def execute_query(self, sql: str) -> list[tuple]:
        rows, _ = self.execute_query_named(sql)
        return rows

    def execute_query_named(self, sql: str) -> tuple[list[tuple], list[str]]:
        import plasma as pm

        sql = self._expand_views(_strip_comments(sql)).strip().rstrip(";")
        result = pm.sql(sql, **self._query_tables())
        table = result.to_arrow()
        columns = [table.column(i).to_pylist() for i in range(table.num_columns)]
        rows = [tuple(col[i] for col in columns) for i in range(table.num_rows)]
        return rows, table.column_names

    def _query_tables(self) -> dict:
        tables = dict(self.tables)
        for name, schema in self.schemas.items():
            if name not in tables:
                tables[name] = self._pa.table(
                    {f.name: self._pa.array([], type=f.type) for f in schema}
                )
        return tables

    def _expand_views(self, sql: str) -> str:
        done: set[str] = set()
        for _ in range(10):
            changed = False
            for name, view_sql in self.views.items():
                if name in done:
                    continue
                pattern = re.compile(rf"(?i)((?:FROM|JOIN)\s+)?\b{re.escape(name)}\b")

                def repl(m, view_sql=view_sql, name=name):
                    if m.group(1):
                        return f"{m.group(1)}({view_sql}) AS {_quote_name(name)}"
                    return f"({view_sql})"

                expanded = pattern.sub(repl, sql)
                if expanded != sql:
                    sql, changed, _ = expanded, True, done.add(name)
            if not changed:
                return sql
        return sql

    def _create(self, sql: str) -> None:
        m = _CREATE.match(sql)
        if not m:
            raise Unsupported(f"cannot parse CREATE statement: {sql[:60]}")
        kind = m["kind"].upper()
        name = _unquote_name(m["name"])
        rest = m["rest"].strip()
        if kind == "TABLE":
            if name in self.views or (name in self.columns and not m["replace"]):
                raise ValueError(f"table {name} already exists")
            if re.match(r"(?is)^AS\b", rest):
                rows, cols = self.execute_query_named(rest[2:])
                self.columns[name] = cols
                self.tables[name] = self._table_from_rows(rows, cols)
                return
            if not rest.startswith("("):
                raise Unsupported(f"CREATE TABLE without column list: {sql[:60]}")
            defs = _split_top(rest[1 : rest.rindex(")")])
            cols: list[str] = []
            fields = []
            for d in defs:
                d = d.strip()
                if not d or _TABLE_CONSTRAINT.match(d):
                    continue
                words = d.split(None, 1)
                col = _unquote_name(words[0])
                sqltype = words[1] if len(words) > 1 else ""
                cols.append(col)
                fields.append((col, _arrow_type(sqltype, self._pa)))
            self.columns[name] = cols
            self.schemas[name] = self._pa.schema(fields)
        elif kind == "INDEX":
            index_name = name
            on = re.match(r"(?is)^ON\s+([^\s(]+)", rest)
            self.indexes[index_name] = _unquote_name(on.group(1)) if on else ""
        elif kind == "VIEW":
            if name in self.views or name in self.columns:
                raise ValueError(f"view {name} already exists")
            view_sql = re.sub(r"(?is)^AS\b", "", rest).strip()
            self.views[name] = view_sql
        else:
            raise Unsupported("triggers are not supported")

    def _insert(self, sql: str) -> None:
        m = _INSERT.match(sql)
        if not m:
            raise Unsupported(f"cannot parse INSERT statement: {sql[:60]}")
        table = _unquote_name(m.group(1))
        cols = [_unquote_name(c) for c in m.group(2).split(",")] if m.group(2) else None
        rest = m.group(4).strip()
        if table not in self.columns and table not in self.tables:
            raise ValueError(f"no such table: {table}")
        if m.group(3).upper() == "VALUES":
            rows: list[tuple] = []
            for tup in _split_top(rest):
                tup = tup.strip()
                if not (tup.startswith("(") and tup.endswith(")")):
                    raise Unsupported(f"cannot parse VALUES row: {tup[:40]}")
                rows.extend(self.execute_query(f"SELECT {tup[1:-1]}"))
        else:
            rows = self.execute_query(rest)
        if not rows:
            return
        if cols is not None:
            names = cols
        elif table in self.columns:
            names = self.columns[table]
        elif table in self.tables:
            names = list(self.tables[table].column_names)
        else:
            raise ValueError(f"no such table: {table}")
        if rows and len(rows[0]) != len(names):
            raise ValueError(f"INSERT into {table}: {len(names)} columns but {len(rows[0])} values")
        data: dict[str, list] = {name: [row[i] for row in rows] for i, name in enumerate(names)}
        for col in self.columns.get(table, []):
            data.setdefault(col, [None] * len(rows))
        if table in self.columns:
            data = {c: data[c] for c in self.columns[table]}
        new = self._pa.table({k: self._pa.array([self._store(v) for v in vals]) for k, vals in data.items()})
        schema = self.schemas.get(table)
        if schema is not None:
            try:
                new = new.cast(schema)
            except Exception:
                pass
        existing = self.tables.get(table)
        if existing is None:
            self.tables[table] = new
        else:
            try:
                new = new.cast(existing.schema)
            except Exception:
                existing = existing.cast(new.schema)
            self.tables[table] = self._pa.concat_tables([existing, new])

    def _update(self, sql: str) -> None:
        m = _UPDATE.match(sql)
        if not m:
            raise Unsupported(f"cannot parse UPDATE statement: {sql[:60]}")
        table = _unquote_name(m.group(1))
        set_part, where = _find_where(m.group(2))
        assigns = {}
        for part in _split_top(set_part):
            col, _, expr = part.partition("=")
            assigns[_unquote_name(col)] = expr.strip()
        if not assigns:
            raise Unsupported(f"cannot parse UPDATE assignments: {sql[:60]}")
        cols = self.columns.get(table) or (list(self.tables[table].column_names) if table in self.tables else None)
        if cols is None:
            raise ValueError(f"no such table: {table}")
        for col in assigns:
            if col not in cols:
                raise ValueError(f"no such column: {col}")
        cond = where.strip() if where else "1=1"
        parts = []
        for col in cols:
            if col in assigns:
                parts.append(f"CASE WHEN ({cond}) THEN ({assigns[col]}) ELSE {_quote_name(col)} END AS {_quote_name(col)}")
            else:
                parts.append(_quote_name(col))
        rows = self.execute_query(f"SELECT {', '.join(parts)} FROM {_quote_name(table)}")
        self.tables[table] = self._table_from_rows(rows, cols)

    def _delete(self, sql: str) -> None:
        m = _DELETE.match(sql)
        if not m:
            raise Unsupported(f"cannot parse DELETE statement: {sql[:60]}")
        table = _unquote_name(m.group(1))
        where = m.group(2)
        keep = f"SELECT * FROM {_quote_name(table)}"
        if where:
            keep += f" WHERE NOT ({where.strip()})"
        rows = self.execute_query(keep)
        if table in self.columns:
            cols = self.columns[table]
        elif table in self.tables:
            cols = list(self.tables[table].column_names)
        else:
            raise ValueError(f"no such table: {table}")
        self.tables[table] = self._table_from_rows(rows, cols)

    def _drop(self, sql: str) -> None:
        m = re.match(r"(?is)^DROP\s+(TABLE|INDEX|VIEW|TRIGGER)\s+(IF\s+EXISTS\s+)?([^\s;]+)", sql)
        if not m:
            raise Unsupported(f"cannot parse DROP statement: {sql[:60]}")
        kind, if_exists, name = m.group(1).upper(), bool(m.group(2)), _unquote_name(m.group(3))
        if kind == "TABLE":
            if name not in self.tables and name not in self.columns:
                if if_exists:
                    return
                raise ValueError(f"no such table: {name}")
            self.tables.pop(name, None)
            self.columns.pop(name, None)
            self.schemas.pop(name, None)
            for idx in [i for i, t in self.indexes.items() if t == name]:
                del self.indexes[idx]
        elif kind == "INDEX":
            if name not in self.indexes:
                if if_exists:
                    return
                raise ValueError(f"no such index: {name}")
            del self.indexes[name]
        elif kind == "VIEW":
            if name not in self.views:
                if if_exists:
                    return
                raise ValueError(f"no such view: {name}")
            del self.views[name]
        else:
            if if_exists:
                return
            raise ValueError(f"no such trigger: {name}")

    def _table_from_rows(self, rows: list[tuple], cols: list[str]):
        data = {c: [self._store(row[i]) for row in rows] for i, c in enumerate(cols)}
        return self._pa.table({c: self._pa.array(vals) for c, vals in data.items()})

    def _store(self, value):
        from decimal import Decimal

        if isinstance(value, Decimal):
            return float(value)
        return value


# --- skip list and reporting ---


def load_skip_list(path: Path = SKIP_LIST) -> dict[str, str]:
    """Load ``skip.list``: one ``relative/path # reason`` per line; ``/`` suffix = directory.

    >>> import tempfile, pathlib
    >>> with tempfile.TemporaryDirectory() as d:
    ...     p = pathlib.Path(d) / "skip.list"
    ...     _ = p.write_text("sqlite/test/select1.test # needs triggers\\nsqlite/test/index/ # bulk\\n\\n# comment\\n")
    ...     load_skip_list(p)
    {'sqlite/test/select1.test': 'needs triggers', 'sqlite/test/index/': 'bulk'}
    """
    skips: dict[str, str] = {}
    if not path.exists():
        return skips
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        entry, _, reason = line.partition("#")
        skips[entry.strip()] = reason.strip()
    return skips


def skip_reason_for(rel_path: str, skips: dict[str, str]) -> str | None:
    """The skip reason for a path, or None; an entry ending in "/" skips a directory.

    >>> skip_reason_for("sqlite/test/index/x.test", {"sqlite/test/index/": "bulk"})
    'bulk'
    >>> skip_reason_for("sqlite/test/select1.test", {"sqlite/test/index/": "bulk"}) is None
    True
    """
    if rel_path in skips:
        return skips[rel_path]
    for entry, reason in skips.items():
        if entry.endswith("/") and rel_path.startswith(entry):
            return reason
    return None


def collect_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted(p.rglob("*.test")))
        elif p.suffix == ".test":
            files.append(p)
    return sorted(set(files))


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


class ConnectionSession(Session):
    """Run records with ``plasma.connect`` on an empty data directory. Plasma runs every statement itself."""

    def __init__(self) -> None:
        import plasma as pm

        self._dir = tempfile.TemporaryDirectory()
        self._con = pm.connect(self._dir.name)

    def execute_statement(self, sql: str) -> None:
        self._con.sql(sql).to_arrow()

    def execute_query(self, sql: str) -> list[tuple]:
        return self.execute_query_named(sql)[0]

    def execute_query_named(self, sql: str) -> tuple[list[tuple], list[str]]:
        table = self._con.sql(sql).to_arrow()
        return [tuple(row) for row in zip(*(c.to_pylist() for c in table.columns))], table.column_names


def session_for(rel_path: str) -> type[Session]:
    """The session that runs a .test file, by where it lives.

    >>> session_for("connection/create_schema.test").__name__
    'ConnectionSession'
    >>> session_for("joins.test").__name__
    'PlasmaSession'
    """
    return ConnectionSession if rel_path.startswith("connection/") else PlasmaSession


def run_files(files: list[Path], session_factory=None, root: Path = HERE, skip_list: dict[str, str] | None = None) -> list[FileReport]:
    """Execute files (fresh session per file) and return one report per file."""
    skips = load_skip_list() if skip_list is None else skip_list
    reports: list[FileReport] = []
    for f in files:
        rel = _rel(f, root)
        reason = skip_reason_for(rel, skips)
        if reason is not None:
            reports.append(FileReport(rel, skip_reason=reason))
            continue
        report = execute_records(run_file(f), (session_factory or session_for(rel))(), rel, profile_for(rel))
        reports.append(report)
    return reports


def print_report(reports: list[FileReport], out=sys.stdout, verbose: bool = False) -> int:
    """Print per-file failures and a per-directory summary; return the process exit code.

    With ``verbose``, every record is printed as pass/fail/skip with its file and line.
    """
    failures = 0
    for rep in reports:
        if rep.skip_reason:
            print(f"{rep.path}: SKIPPED ({rep.skip_reason})", file=out)
            continue
        failures += rep.failed
        print(
            f"{rep.path}: {rep.total} records, {rep.passed} pass, {rep.failed} fail, {rep.skipped} skip",
            file=out,
        )
        for o in rep.outcomes:
            if o.status == "fail":
                sql = " ".join(o.sql.split())[:80]
                print(f"  FAIL {rep.path}:{o.line} {o.kind}: {o.detail} [sql: {sql}]", file=out)
            elif verbose:
                print(f"  {o.status.upper()} {rep.path}:{o.line} {o.kind} {o.detail}", file=out)
    directories: dict[str, list[int]] = {}
    for rep in reports:
        directory = rep.path.rsplit("/", 1)[0] if "/" in rep.path else "."
        stats = directories.setdefault(directory, [0, 0, 0, 0])
        if rep.skip_reason:
            stats[3] += 1
            continue
        stats[0] += rep.total
        stats[1] += rep.passed
        stats[2] += rep.failed
        stats[3] += rep.skipped
    print("per directory:", file=out)
    for directory in sorted(directories):
        total, passed, failed, skipped = directories[directory]
        rate = f"{100 * passed / total:.1f}%" if total else "n/a"
        print(
            f"  {directory}: {total} records, {rate} pass, {failed} fail, {skipped} skip",
            file=out,
        )
    total = sum(r.total for r in reports if not r.skip_reason)
    passed = sum(r.passed for r in reports if not r.skip_reason)
    rate = f"{100 * passed / total:.1f}%" if total else "n/a"
    print(f"total: {total} records, {rate} pass, failures: {failures}", file=out)
    return 1 if failures else 0


def print_skip_list(skips: dict[str, str], files: list[Path], root: Path = HERE, out=sys.stdout) -> None:
    """Print skip-list entries that no vendored file matched (tracked as not vendored)."""
    present = {_rel(f, root) for f in files}
    for entry, reason in skips.items():
        if entry.endswith("/"):
            matched = any(p.startswith(entry) for p in present)
        else:
            matched = entry in present
        if not matched:
            print(f"skip list: {entry} (not vendored) - {reason}", file=out)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="*", type=Path, default=[HERE], help=".test files or directories (default: this directory)")
    parser.add_argument("--skip-list", type=Path, default=SKIP_LIST, help="file with skipped paths and reasons")
    parser.add_argument("--parse-only", action="store_true", help="only parse, do not execute")
    parser.add_argument("-v", "--verbose", action="store_true", help="print every record's pass/fail/skip with file and line")
    args = parser.parse_args(argv[1:])
    files = collect_files(args.paths)
    if args.parse_only:
        for f in files:
            print(f"{f}: {len(run_file(f))} records parsed")
        return 0
    skips = load_skip_list(args.skip_list)
    reports = run_files(files, skip_list=skips)
    code = print_report(reports, verbose=args.verbose)
    print_skip_list(skips, files, out=sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
