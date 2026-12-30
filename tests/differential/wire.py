"""Wire format and type-aware result comparison for differential testing.

Both engines' rows are normalized to JSON-safe cells ``[tag, text]`` with
:func:`encode_value`, so they can cross the subprocess boundary to the
reference worker (JSON lines) and be compared without caring where they came
from. Comparison is type-aware: integers, floats and decimals compare
numerically (exact for ints, tolerance for floats), ``NULL`` only equals
``NULL``, strings and bytes exactly, and values of different kinds never match.

>>> encode_value(None)
['null', '']
>>> encode_value(True)
['int', '1']
>>> encode_value(2 ** 60)
['int', '1152921504606846976']
>>> encode_value(0.1)
['float', '0.1']
>>> encode_value(float("nan"))
['float', 'nan']
>>> value_equal(encode_value(1), encode_value(1.0))
True
>>> value_equal(encode_value(1), encode_value("1"))
False
>>> value_equal(encode_value(None), encode_value(None))
True
>>> compare_rows([[encode_value(2)], [encode_value(1)]], [[encode_value(1.0)], [encode_value(2)]]) is None
True
"""

from __future__ import annotations

import base64
import datetime
import math
from decimal import Decimal

NUMERIC_TAGS = {"int", "float", "decimal"}
REL_TOL = 1e-9
ABS_TOL = 1e-12


def _float_text(x: float) -> str:
    if math.isnan(x):
        return "nan"
    if math.isinf(x):
        return "inf" if x > 0 else "-inf"
    return repr(x)


def encode_value(value) -> list:
    """Normalize one result value to a JSON-safe ``[tag, text]`` cell.

    >>> encode_value("hi")
    ['str', 'hi']
    >>> encode_value(b"\\x00\\xff")
    ['bytes', '00ff']
    >>> encode_value(Decimal("1.5"))
    ['decimal', '1.5']
    """
    if value is None:
        return ["null", ""]
    if isinstance(value, bool):
        return ["int", "1" if value else "0"]
    if isinstance(value, int):
        return ["int", str(value)]
    if isinstance(value, float):
        return ["float", _float_text(value)]
    if isinstance(value, Decimal):
        return ["decimal", str(value)]
    if isinstance(value, str):
        return ["str", value]
    if isinstance(value, (bytes, bytearray, memoryview)):
        return ["bytes", bytes(value).hex()]
    if isinstance(value, datetime.datetime):
        return ["datetime", value.isoformat()]
    if isinstance(value, datetime.date):
        return ["date", value.isoformat()]
    if isinstance(value, datetime.time):
        return ["time", value.isoformat()]
    return ["other", repr(value)]


def encode_row(row) -> list:
    """Encode one result row.

    >>> encode_row((1, "x", None))
    [['int', '1'], ['str', 'x'], ['null', '']]
    """
    return [encode_value(v) for v in row]


def _as_float(text: str) -> float:
    return float(text)


def value_equal(a: list, b: list, rel_tol: float = REL_TOL, abs_tol: float = ABS_TOL) -> bool:
    """Type-aware equality of two encoded cells; floats compare with tolerance.

    >>> value_equal(encode_value(0.1 + 0.2), encode_value(0.3))
    True
    >>> value_equal(encode_value(float("inf")), encode_value(float("inf")))
    True
    >>> value_equal(encode_value(float("nan")), encode_value(float("nan")))
    True
    >>> value_equal(encode_value(float("nan")), encode_value(1.0))
    False
    >>> value_equal(encode_value(2 ** 60), encode_value(float(2 ** 60)))
    True
    """
    ta, va = a[0], a[1]
    tb, vb = b[0], b[1]
    if ta == "null" or tb == "null":
        return ta == tb
    if ta in NUMERIC_TAGS and tb in NUMERIC_TAGS:
        if ta == "int" and tb == "int":
            return va == vb
        fa, fb = _as_float(va), _as_float(vb)
        if math.isnan(fa) or math.isnan(fb):
            return math.isnan(fa) and math.isnan(fb)
        return math.isclose(fa, fb, rel_tol=rel_tol, abs_tol=abs_tol)
    if ta != tb:
        return False
    return va == vb


def row_equal(a: list, b: list, rel_tol: float = REL_TOL, abs_tol: float = ABS_TOL) -> bool:
    """Two encoded rows are equal when they have the same width and equal cells.

    >>> row_equal(encode_row((1, "x")), encode_row((1.0, "x")))
    True
    >>> row_equal(encode_row((1,)), encode_row((1, 2)))
    False
    """
    return len(a) == len(b) and all(value_equal(x, y, rel_tol, abs_tol) for x, y in zip(a, b))


def canonical_key(cell: list) -> tuple:
    """A cheap exact-match bucket key for a cell; approximate matches fall back to a scan.

    >>> canonical_key(encode_value(1)) == canonical_key(encode_value(1.0))
    True
    >>> canonical_key(encode_value(2 ** 60)) == canonical_key(encode_value(2 ** 60 + 1))
    False
    """
    tag, text = cell[0], cell[1]
    if tag in NUMERIC_TAGS:
        if tag == "int":
            n = int(text)
            if -(2**53) <= n <= 2**53:
                return ("num", repr(float(n)))
            return ("bignum", text)
        try:
            return ("num", repr(_as_float(text)))
        except ValueError:
            return (tag, text)
    return (tag, text)


def compare_rows(rows_a: list, rows_b: list, max_shown: int = 5, rel_tol: float = REL_TOL, abs_tol: float = ABS_TOL) -> str | None:
    """Compare two encoded row sets order-insensitively; None when equal, else a diff detail.

    Rows match as multisets: every row of one side must pair with an equal row
    of the other.

    >>> compare_rows([[encode_value(2)], [encode_value(1)]], [[encode_value(1)], [encode_value(2)]]) is None
    True
    >>> compare_rows([[encode_value(1)]], [[encode_value(1)], [encode_value(2)]])
    'row count differs: 1 vs 2; unmatched reference rows: (2)'
    >>> compare_rows([[encode_value(9)]], [[encode_value(1)]])
    'unmatched plasma rows: (9); unmatched reference rows: (1)'
    """
    detail = None
    if len(rows_a) != len(rows_b):
        detail = f"row count differs: {len(rows_a)} vs {len(rows_b)}"
    remaining = list(rows_b)
    buckets: dict[tuple, list[int]] = {}
    for i, row in enumerate(remaining):
        buckets.setdefault(tuple(canonical_key(c) for c in row), []).append(i)
    extra: list[list] = []
    for row in rows_a:
        key = tuple(canonical_key(c) for c in row)
        matched = False
        for i in list(buckets.get(key, ())):
            if remaining[i] is not None and row_equal(row, remaining[i], rel_tol, abs_tol):
                remaining[i] = None
                matched = True
                break
        if not matched:
            for i, other in enumerate(remaining):
                if other is not None and row_equal(row, other, rel_tol, abs_tol):
                    remaining[i] = None
                    matched = True
                    break
        if not matched:
            extra.append(row)
    missing = [r for r in remaining if r is not None]
    if detail is None and not extra and not missing:
        return None
    parts = [p for p in (detail,) if p]
    if extra:
        parts.append(f"unmatched plasma rows: {format_rows(extra, max_shown)}")
    if missing:
        parts.append(f"unmatched reference rows: {format_rows(missing, max_shown)}")
    return "; ".join(parts)


def format_cell(cell: list) -> str:
    """Render one encoded cell for a mismatch report.

    >>> format_cell(encode_value(None))
    'NULL'
    >>> format_cell(encode_value("x"))
    "'x'"
    >>> format_cell(encode_value(2.5))
    '2.5'
    """
    tag, text = cell[0], cell[1]
    if tag == "null":
        return "NULL"
    if tag == "str":
        return repr(text)
    if tag == "bytes":
        return f"0x{text}"
    if tag == "decimal":
        return f"{text} (decimal)"
    return text


def format_rows(rows: list, max_shown: int = 5) -> str:
    """Render encoded rows one per line for a mismatch report.

    >>> print(format_rows([encode_row((1, "a")), encode_row((2, None))]))
    (1, 'a')
    (2, NULL)
    >>> format_rows([encode_row((i,)) for i in range(8)], max_shown=2)
    '(0)\\n(1)\\n... 6 more'
    """
    lines = [f"({', '.join(format_cell(c) for c in row)})" for row in rows[:max_shown]]
    if len(rows) > max_shown:
        lines.append(f"... {len(rows) - max_shown} more")
    return "\n".join(lines)


def table_to_b64(table) -> str:
    """Serialize a pyarrow table as base64 Arrow IPC, for the worker protocol."""
    import pyarrow as pa

    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    return base64.b64encode(sink.getvalue().to_pybytes()).decode("ascii")


def table_from_b64(text: str):
    """Inverse of :func:`table_to_b64`.

    >>> import pyarrow as pa
    >>> t = pa.table({"a": [1, 2]})
    >>> table_from_b64(table_to_b64(t)).to_pylist()
    [{'a': 1}, {'a': 2}]
    """
    import pyarrow as pa

    reader = pa.ipc.open_stream(pa.BufferReader(base64.b64decode(text)))
    return reader.read_all()
