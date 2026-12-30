"""The read-only rules of the MCP server: which statements may run, which paths may be read, and how
large a result may be. Everything here is checked before a query reaches the engine.

>>> from plasma.mcp.safety import check_read_only
>>> check_read_only("SELECT 1")
'SELECT'
"""

import os
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

DEFAULT_MAX_ROWS = 1000
DEFAULT_MAX_BYTES = 1 << 20
DEFAULT_MAX_SECONDS = 60.0

_QUERY_STARTS = {"SELECT", "VALUES", "WITH", "TABLE"}
_FORBIDDEN = {
    "ALTER", "ATTACH", "BEGIN", "CALL", "COMMIT", "COPY", "CREATE", "DELETE", "DETACH", "DROP",
    "EXECUTE", "EXPLAIN", "GRANT", "INSERT", "MERGE", "PRAGMA", "REVOKE", "ROLLBACK", "TRUNCATE",
    "UPDATE", "VACUUM",
}

_TOKEN = re.compile(
    r"'(?:[^']|'')*'"
    r'|"(?:[^"]|"")*"'
    r"|--[^\n]*"
    r"|/\*.*?\*/"
    r"|[A-Za-z_][A-Za-z0-9_$]*"
    r"|[;()]"
    r"|\S",
    re.S,
)


class Refused(ValueError):
    """A statement or path the read-only server refuses before anything runs.

    >>> from plasma.mcp.safety import check_read_only
    >>> try:
    ...     check_read_only("DROP VIEW v")
    ... except Refused as e:
    ...     print(e)
    read-only server: only queries run here (SELECT, VALUES, WITH, TABLE); `DROP` is not one
    """


@dataclass(frozen=True)
class Limits:
    """How much of a result the server returns: rows, bytes and seconds, checked while the rows stream in.

    >>> Limits()
    Limits(max_rows=1000, max_bytes=1048576, max_seconds=60.0)
    >>> Limits(max_rows=10).max_rows
    10
    """

    max_rows: int = DEFAULT_MAX_ROWS
    max_bytes: int = DEFAULT_MAX_BYTES
    max_seconds: float = DEFAULT_MAX_SECONDS


def check_read_only(sql: str) -> str:
    """Allow only a single query statement, and return its first keyword.

    The engine parses a statement as DDL or DML only when its first keyword is CREATE, DROP, INSERT,
    COPY or EXPLAIN, so allowing only query starts plus one statement per call means no write or DDL
    ever reaches the engine; the capi refuses non-queries as a second line. Strings, quoted names
    and comments are not keywords, and keywords inside parentheses cannot start a statement.

    >>> check_read_only("WITH x AS (SELECT 1) SELECT * FROM x")
    'WITH'
    >>> check_read_only("select 'insert into t' from t -- drop table t")
    'SELECT'
    >>> try:
    ...     check_read_only("SELECT 1; DROP VIEW v")
    ... except Refused as e:
    ...     print(e)
    read-only server: expected one statement, but found 2; run one statement at a time
    """
    statements = _statements(sql)
    if not statements:
        raise Refused("read-only server: the SQL text has no statement; write a query such as SELECT 1")
    if len(statements) > 1:
        raise Refused(
            f"read-only server: expected one statement, but found {len(statements)}; run one statement at a time"
        )
    words = statements[0]
    first = words[0] if words else None
    if first is not None and first[0] == "(":
        return "("
    if first is None or first[2] or first[1].upper() not in _QUERY_STARTS:
        found = "nothing" if first is None else f"`{first[1]}`"
        raise Refused(
            f"read-only server: only queries run here (SELECT, VALUES, WITH, TABLE); {found} is not one"
        )
    depth = 0
    for kind, text, quoted in words:
        if kind == "(":
            depth += 1
        elif kind == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and not quoted and text.upper() in _FORBIDDEN:
            raise Refused(
                f"read-only server: `{text.upper()}` is not allowed; this server runs read-only queries, no writes or DDL"
            )
    return first[1].upper()


def check_path(path, allow=()) -> Path:
    """Resolve ``path`` and require it to be one of the allowed roots or inside one of them.

    Without ``allow`` the working directory is the only allowed root.

    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as d:
    ...     p = check_path(d + "/t.parquet", [d])
    ...     p.name
    't.parquet'
    >>> with tempfile.TemporaryDirectory() as d:
    ...     try:
    ...         check_path("/etc/passwd", [d])
    ...     except Refused as e:
    ...         print(str(e).startswith("`/etc/passwd` is outside the allowed roots"))
    True
    """
    resolved = Path(os.path.expanduser(str(path))).resolve()
    roots = [Path(os.path.expanduser(str(a))).resolve() for a in allow] or [Path.cwd().resolve()]
    if not any(resolved == root or root in resolved.parents for root in roots):
        shown = ", ".join(str(root) for root in roots)
        raise Refused(
            f"`{path}` is outside the allowed roots ({shown}); pass --allow PATH to allow it"
        )
    return resolved


def render_table(columns: list[str], rows: list[list], cap: int) -> tuple[str, bool]:
    """Render rows as a compact text table, capped at ``cap`` characters; the flag says it was cut.

    Cells longer than 40 characters are shortened, and the table stops before the cap.

    >>> text, cut = render_table(["city", "qty"], [["Oslo", 2], ["Lima", 5]], 10_000)
    >>> print(text)
    city | qty
    -----+----
    Oslo | 2
    Lima | 5
    >>> cut
    False
    >>> render_table(["a"], [[i] for i in range(1000)], 200)[1]
    True
    """
    body = [[_cell(value) for value in row] for row in rows]
    widths = []
    for i, column in enumerate(columns):
        width = len(_cell(column))
        for row in body:
            width = max(width, len(row[i]))
        widths.append(min(width, 40))
    header = _line([_cell(c) for c in columns], widths)
    separator = "-+-".join("-" * w for w in widths)
    lines = [header, separator]
    size = len(header) + len(separator) + 2
    truncated = False
    for row in body:
        line = _line(row, widths)
        if size + len(line) + 1 > cap:
            truncated = True
            break
        lines.append(line)
        size += len(line) + 1
    return "\n".join(lines), truncated


def _statements(sql: str) -> list[list[tuple]]:
    statements = [[]]
    for match in _TOKEN.finditer(sql):
        text = match.group(0)
        if text.startswith("'") or text.startswith("--") or text.startswith("/*"):
            continue
        if text.startswith('"'):
            statements[-1].append(("word", text[1:-1].replace('""', '"'), True))
        elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", text):
            statements[-1].append(("word", text, False))
        elif text == ";":
            statements.append([])
        elif text in "()":
            statements[-1].append((text, text, False))
    return [s for s in statements if s]


def _cell(value) -> str:
    if value is None:
        return "NULL"
    text = str(value)
    return text if len(text) <= 40 else text[:39] + "..."


def _line(cells: list[str], widths: list[int]) -> str:
    return " | ".join(cell.ljust(widths[i]) for i, cell in enumerate(cells)).rstrip()


def jsonable(value):
    """Convert one Arrow value to something JSON can carry.

    >>> from plasma.mcp.safety import jsonable
    >>> jsonable(None), jsonable(3), jsonable("x")
    (None, 3, 'x')
    >>> jsonable(b"ab"), jsonable(Decimal("1.5")), jsonable(datetime(2026, 1, 31, 12, 0, 0))
    ('6162', '1.5', '2026-01-31T12:00:00')
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return str(value)
