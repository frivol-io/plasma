"""Minimal sqllogictest file parser and runner.

Parses the sqllogictest format (https://sqlite.org/sqllogictest/doc/trunk/about.wiki):
``statement ok``, ``statement error``, ``query <types> [sort] [label]`` with a ``----``
separator before the expected results, ``hash-threshold``, ``halt``, ``skipif``/``onlyif``.

Until the engine is wired up, ``run_file`` only validates that files parse; executing records
against Plasma is tracked in the SQL conformance epic.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

QUERY_TYPES = set("TIR")
SORT_MODES = {"nosort", "rowsort", "valuesort"}


class ParseError(Exception):
    """A sqllogictest file is malformed."""


@dataclass
class Record:
    kind: str  # "statement" or "query"
    line: int
    sql: str
    expect_error: bool = False
    types: str = ""
    sort: str = "nosort"
    expected: list[str] = field(default_factory=list)


def parse(text: str, name: str = "<string>") -> list[Record]:
    """Parse sqllogictest text into records."""
    records: list[Record] = []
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
            i += 1
            continue
        if head in {"hash-threshold", "halt", "mode", "loop", "endloop", "control"}:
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
            types = words[1]
            if not set(types) <= QUERY_TYPES:
                raise ParseError(f"{name}:{lineno}: unknown column types {types!r} (use T, I, R)")
            sort = words[2] if len(words) > 2 else "nosort"
            if sort not in SORT_MODES:
                raise ParseError(f"{name}:{lineno}: unknown sort mode {sort!r}")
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
                Record("query", lineno, "\n".join(sql_lines), types=types, sort=sort, expected=expected)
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
    """Parse one file. Execution against Plasma is not implemented yet."""
    return parse(path.read_text(encoding="utf-8"), str(path))


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).parent
    files = sorted(root.rglob("*.test"))
    for f in files:
        print(f"{f}: {len(run_file(f))} records parsed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
