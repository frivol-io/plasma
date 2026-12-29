"""Lazy dataframes: expression trees sent to the Blood engine through the C API.

A :class:`LazyFrame` builds a logical plan in Blood from expression trees; nothing is
translated to SQL. ``collect`` runs the plan on all cores and returns a ``pyarrow.Table``.

>>> import plasma as pm
>>> import pyarrow as pa
>>> orders = pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
>>> pm.from_arrow(orders).filter(pm.col("qty") > 2).select(pm.col("city"), (pm.col("qty") * 2).alias("double")).sort(pm.col("double").desc()).collect().to_pydict()
{'city': ['Lima', 'Oslo'], 'double': [10, 6]}
"""

import ctypes
import json
import os

from plasma import _native
from plasma._sql import (
    _ARRAY_RELEASE,
    _ARRAY_SLOTS,
    _SCHEMA_RELEASE,
    _SCHEMA_SLOTS,
    _address,
    _engine,
    _export,
    _pyarrow,
    _release,
)

_SOURCE = "frame_src"


class Expr:
    """One node of a dataframe expression tree, sent to Blood as JSON.

    Build expressions with :func:`col`, :func:`lit` and the aggregate functions, and combine
    them with operators: ``pm.col("qty") * 2 > 4``.

    >>> import plasma as pm
    >>> (pm.col("qty") * 2).alias("double").to_json()
    {'expr': {'Bin': {'op': '*', 'args': [{'Col': {'name': 'qty'}}, {'Lit': {'value': {'Int': {'value': 2}}}}]}}, 'name': 'double'}
    """

    __slots__ = ("_d",)

    def __init__(self, d):
        """Wrap the JSON tree of the expression.

        >>> import plasma as pm
        >>> pm.Expr({"Col": {"name": "a"}}).to_json()
        '{"Col":{"name":"a"}}'
        """
        self._d = d

    def to_json(self) -> str:
        """The JSON form sent to Blood.

        >>> import plasma as pm
        >>> pm.col("qty").to_json()
        '{"Col":{"name":"qty"}}'
        """
        return json.dumps(self._d, separators=(",", ":"))

    def alias(self, name: str) -> "Aliased":
        """A name for this expression in a select or aggregate list.

        >>> import plasma as pm
        >>> pm.col("qty").alias("q").name
        'q'
        """
        return Aliased(self, name)

    def cast(self, type_name: str) -> "Expr":
        """Cast to a SQL type name, as in ``CAST(x AS text)``.

        >>> import plasma as pm
        >>> pm.col("qty").cast("text").to_json()
        '{"Cast":{"arg":{"Col":{"name":"qty"}},"to":"text"}}'
        """
        return Expr({"Cast": {"arg": self._d, "to": type_name}})

    def desc(self) -> "Desc":
        """Sort descending by this expression, for :meth:`LazyFrame.sort`.

        >>> import plasma as pm
        >>> pm.col("qty").desc().desc
        True
        """
        return Desc(self, True)

    def _bin(self, op, other):
        return Expr({"Bin": {"op": op, "args": [self._d, _expr(other)._d]}})

    def __add__(self, other): return self._bin("+", other)
    def __sub__(self, other): return self._bin("-", other)
    def __mul__(self, other): return self._bin("*", other)
    def __truediv__(self, other): return self._bin("/", other)
    def __mod__(self, other): return self._bin("%", other)
    def __eq__(self, other): return self._bin("=", other)
    def __ne__(self, other): return self._bin("<>", other)
    def __lt__(self, other): return self._bin("<", other)
    def __le__(self, other): return self._bin("<=", other)
    def __gt__(self, other): return self._bin(">", other)
    def __ge__(self, other): return self._bin(">=", other)
    def __and__(self, other): return self._bin("and", other)
    def __or__(self, other): return self._bin("or", other)
    def __invert__(self): return Expr({"Un": {"op": "not", "arg": self._d}})
    def __neg__(self): return Expr({"Un": {"op": "neg", "arg": self._d}})

    __hash__ = None


class Aliased:
    """An expression with a name, from ``expr.alias("name")``.

    >>> import plasma as pm
    >>> pm.col("a").alias("b").name
    'b'
    """

    __slots__ = ("expr", "name")

    def __init__(self, expr: Expr, name: str):
        """Pair the ``expr`` with its ``name``.

        >>> import plasma as pm
        >>> a = pm.col("a").alias("b")
        >>> (a.expr.to_json(), a.name)
        ('{"Col":{"name":"a"}}', 'b')
        """
        self.expr = expr
        self.name = name

    def to_json(self) -> dict:
        """The ``{"expr": ..., "name": ...}`` form of a select or aggregate item.

        >>> import plasma as pm
        >>> pm.col("a").alias("b").to_json()
        {'expr': {'Col': {'name': 'a'}}, 'name': 'b'}
        """
        return {"expr": self.expr._d, "name": self.name}


class Desc:
    """A descending sort key, from ``expr.desc()``.

    >>> import plasma as pm
    >>> pm.col("a").desc().expr.to_json()
    '{"Col":{"name":"a"}}'
    """

    __slots__ = ("expr", "desc")

    def __init__(self, expr: Expr, desc: bool):
        """A sort key: the ``expr`` and whether it is ``desc``ending.

        >>> import plasma as pm
        >>> pm.col("a").desc().desc
        True
        """
        self.expr = expr
        self.desc = desc


def _expr(value) -> Expr:
    if isinstance(value, Expr):
        return value
    return lit(value)


def _name_of(e) -> str:
    if isinstance(e, Aliased):
        return e.name
    if isinstance(e, Expr) and isinstance(e._d, dict) and "Col" in e._d:
        return e._d["Col"]["name"]
    return "?column?"


def _named(e) -> dict:
    if isinstance(e, Aliased):
        return e.to_json()
    return {"expr": _expr(e)._d, "name": _name_of(e)}


def col(name: str) -> Expr:
    """A column by name.

    >>> import plasma as pm
    >>> pm.col("city").to_json()
    '{"Col":{"name":"city"}}'
    """
    return Expr({"Col": {"name": name}})


def lit(value) -> Expr:
    """A literal: null, bool, int, float or text. An int stays an integer, a float a double.

    >>> import plasma as pm
    >>> pm.lit(2).to_json()
    '{"Lit":{"value":{"Int":{"value":2}}}}'
    >>> pm.lit("x").to_json()
    '{"Lit":{"value":{"Text":{"value":"x"}}}}'
    """
    if value is None:
        return Expr({"Lit": {"value": {"Null": {}}}})
    if isinstance(value, bool):
        return Expr({"Lit": {"value": {"Bool": {"value": value}}}})
    if isinstance(value, int):
        return Expr({"Lit": {"value": {"Int": {"value": value}}}})
    if isinstance(value, float):
        return Expr({"Lit": {"value": {"Float": {"value": value}}}})
    return Expr({"Lit": {"value": {"Text": {"value": str(value)}}}})


def _agg(name: str, value) -> Expr:
    return Expr({"Agg": {"name": name, "args": [_expr(value)._d], "distinct": False}})


def sum(value) -> Expr:
    """``sum`` of an expression in a group.

    >>> import plasma as pm
    >>> pm.sum(pm.col("qty")).alias("total").to_json()
    {'expr': {'Agg': {'name': 'sum', 'args': [{'Col': {'name': 'qty'}}], 'distinct': False}}, 'name': 'total'}
    """
    return _agg("sum", value)


def min(value) -> Expr:
    """The smallest value of an expression in a group.

    >>> import plasma as pm
    >>> pm.min(pm.col("qty")).to_json()
    '{"Agg":{"name":"min","args":[{"Col":{"name":"qty"}}],"distinct":false}}'
    """
    return _agg("min", value)


def max(value) -> Expr:
    """The largest value of an expression in a group.

    >>> import plasma as pm
    >>> pm.max(pm.col("qty")).to_json()
    '{"Agg":{"name":"max","args":[{"Col":{"name":"qty"}}],"distinct":false}}'
    """
    return _agg("max", value)


def avg(value) -> Expr:
    """The average of an expression in a group.

    >>> import plasma as pm
    >>> pm.avg(pm.col("qty")).to_json()
    '{"Agg":{"name":"avg","args":[{"Col":{"name":"qty"}}],"distinct":false}}'
    """
    return _agg("avg", value)


def count(value=None) -> Expr:
    """How many rows, or rows with a non-null value, a group has.

    >>> import plasma as pm
    >>> pm.count().to_json()
    '{"Agg":{"name":"count","args":[{"Lit":{"value":{"Int":{"value":1}}}}],"distinct":false}}'
    """
    if value is None:
        return _agg("count", 1)
    return _agg("count", value)


class LazyFrame:
    """A lazy dataframe: operations build a plan in Blood; ``collect`` runs it.

    >>> import plasma as pm, pyarrow as pa
    >>> f = pm.from_arrow(pa.table({"a": [1, 2, 3], "b": [10, 20, 30]}))
    >>> f.filter(pm.col("a") > 1).select(pm.col("a"), pm.col("b")).collect().to_pydict()
    {'a': [2, 3], 'b': [20, 30]}
    """

    def __init__(self, files, tables, results, exported, ops):
        """A frame over the named inputs with the ``ops`` to run; see :func:`from_arrow`.

        >>> import plasma as pm, pyarrow as pa
        >>> len(pm.from_arrow(pa.table({"a": [1]}))._ops)
        0
        """
        self._files = files
        self._tables = tables
        self._results = results
        self._exported = exported
        self._ops = ops

    def _with_op(self, op: dict) -> "LazyFrame":
        return LazyFrame(self._files, self._tables, self._results, self._exported, self._ops + [op])

    def select(self, *exprs) -> "LazyFrame":
        """Compute columns: expressions, each ``expr.alias("name")`` for a name.

        >>> import plasma as pm, pyarrow as pa
        >>> pm.from_arrow(pa.table({"a": [1]})).select((pm.col("a") + 1).alias("b")).collect().to_pydict()
        {'b': [2]}
        """
        return self._with_op({"select": [_named(e) for e in exprs]})

    def filter(self, condition) -> "LazyFrame":
        """Keep the rows for which the condition is true.

        >>> import plasma as pm, pyarrow as pa
        >>> pm.from_arrow(pa.table({"a": [1, 2, 3]})).filter(pm.col("a") >= 2).collect().to_pydict()
        {'a': [2, 3]}
        """
        return self._with_op({"filter": _expr(condition)._d})

    def sort(self, *keys) -> "LazyFrame":
        """Sort by expressions; ``expr.desc()`` sorts descending.

        >>> import plasma as pm, pyarrow as pa
        >>> pm.from_arrow(pa.table({"a": [2, 1]})).sort(pm.col("a")).collect().to_pydict()
        {'a': [1, 2]}
        """
        out = []
        for k in keys:
            if isinstance(k, Desc):
                out.append({"expr": k.expr._d, "desc": True})
            else:
                out.append({"expr": _expr(k)._d, "desc": False})
        return self._with_op({"sort": out})

    def limit(self, count: int, offset: int = 0) -> "LazyFrame":
        """At most ``count`` rows, after skipping ``offset``.

        >>> import plasma as pm, pyarrow as pa
        >>> pm.from_arrow(pa.table({"a": [1, 2, 3]})).limit(1, offset=1).collect().to_pydict()
        {'a': [2]}
        """
        return self._with_op({"limit": count, "offset": offset})

    def group_by(self, *keys) -> "Grouped":
        """Group by expressions; then ``agg`` computes one row per group.

        >>> import plasma as pm, pyarrow as pa
        >>> t = pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
        >>> pm.from_arrow(t).group_by(pm.col("city")).agg(pm.sum(pm.col("qty")).alias("total")).sort(pm.col("city")).collect().to_pydict()
        {'city': ['Lima', 'Oslo'], 'total': [5, 5]}
        """
        return Grouped(self, [_expr(k) for k in keys])

    def collect(self):
        """Run the plan on all cores and return a ``pyarrow.Table``.

        >>> import plasma as pm, pyarrow as pa
        >>> pm.from_arrow(pa.table({"a": [1]})).collect().to_pydict()
        {'a': [1]}
        """
        pa = _pyarrow("a result")
        request = json.dumps({
            "source": _SOURCE,
            "ops": self._ops,
            "files": self._files,
            "tables": self._tables,
            "results": self._results,
        }).encode()
        exported = self._exported
        count = len(exported)
        schemas = (ctypes.c_uint64 * count)(*[ctypes.addressof(s) for s, _ in exported])
        arrays = (ctypes.c_uint64 * count)(*[ctypes.addressof(a) for _, a in exported])
        lib = _native.library()
        out_schema = (ctypes.c_uint64 * _SCHEMA_SLOTS)()
        out_array = (ctypes.c_uint64 * _ARRAY_SLOTS)()
        try:
            _engine(
                "plasma_frame",
                request,
                len(request),
                schemas,
                count,
                arrays,
                count,
                ctypes.addressof(out_schema),
                ctypes.addressof(out_array),
                _address(lib.plasma_arrow_release_schema),
                _address(lib.plasma_arrow_release_array),
            )
            schema = pa.Schema._import_from_c(ctypes.addressof(out_schema))
            batch = pa.RecordBatch._import_from_c(ctypes.addressof(out_array), schema)
            return pa.Table.from_batches([batch], schema=schema)
        finally:
            for schema, array in exported:
                _release(array, _ARRAY_RELEASE)
                _release(schema, _SCHEMA_RELEASE)


class Grouped:
    """A frame with its group keys, from :meth:`LazyFrame.group_by`; call ``agg``.

    >>> import plasma as pm, pyarrow as pa
    >>> pm.from_arrow(pa.table({"g": ["a", "a", "b"], "v": [1, 2, 3]})).group_by(pm.col("g")).agg(pm.count().alias("n")).sort(pm.col("g")).collect().to_pydict()
    {'g': ['a', 'b'], 'n': [2, 1]}
    """

    def __init__(self, frame: LazyFrame, keys):
        """The ``frame`` and its group key ``keys``; call :meth:`agg`.

        >>> import plasma as pm, pyarrow as pa
        >>> g = pm.from_arrow(pa.table({"g": ["a"], "v": [1]})).group_by(pm.col("g"))
        >>> g.agg(pm.count().alias("n")).collect().to_pydict()
        {'g': ['a'], 'n': [1]}
        """
        self._frame = frame
        self._keys = keys

    def agg(self, *exprs) -> LazyFrame:
        """One row per group: the keys and the aggregate expressions, each aliased.

        >>> import plasma as pm, pyarrow as pa
        >>> pm.from_arrow(pa.table({"g": ["a", "a"], "v": [1, 2]})).group_by(pm.col("g")).agg(pm.max(pm.col("v")).alias("m")).collect().to_pydict()
        {'g': ['a'], 'm': [2]}
        """
        op = {
            "groups": [_named(k) for k in self._keys],
            "aggs": [_named(e) for e in exprs],
        }
        return self._frame._with_op({"agg": op})


def from_arrow(table) -> LazyFrame:
    """A frame over a ``pyarrow.Table`` or ``RecordBatch``, a pandas ``DataFrame``, or any
    object with ``__arrow_c_stream__``.

    >>> import plasma as pm, pyarrow as pa
    >>> pm.from_arrow(pa.table({"a": [1, 2]})).collect().num_rows
    2
    """
    return LazyFrame([], [_SOURCE], [], _export(table), [])


def from_pandas(df) -> LazyFrame:
    """A frame over a pandas ``DataFrame``.

    >>> import plasma as pm
    >>> import pandas as pd
    >>> pm.from_pandas(pd.DataFrame({"a": [1, 2]})).collect().num_rows
    2
    """
    pa = _pyarrow("a pandas DataFrame")
    return from_arrow(pa.Table.from_pandas(df, preserve_index=False))


def scan_csv(path) -> LazyFrame:
    """A lazy frame over a CSV file; the header names the columns and types are inferred.

    >>> import plasma as pm, tempfile, os
    >>> with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
    ...     _ = f.write("city,qty\\nOslo,2\\nLima,5\\n")
    ...     path = f.name
    >>> pm.scan_csv(path).filter(pm.col("qty") > 2).collect().to_pydict()
    {'city': ['Lima'], 'qty': [5]}
    >>> os.unlink(path)
    """
    return LazyFrame([{"name": _SOURCE, "path": os.fspath(path)}], [], [], [], [])


def scan_parquet(path) -> LazyFrame:
    """A lazy frame over a Parquet file.

    >>> import plasma as pm, pyarrow as pa, pyarrow.parquet as pq, tempfile, os
    >>> with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as f:
    ...     path = f.name
    >>> _ = pq.write_table(pa.table({"a": [1, 2]}), path)
    >>> pm.scan_parquet(path).collect().to_pydict()
    {'a': [1, 2]}
    >>> os.unlink(path)
    """
    return LazyFrame([{"name": _SOURCE, "path": os.fspath(path)}], [], [], [], [])


def read_csv(path):
    """Read a CSV file into a ``pyarrow.Table`` right away.

    >>> import plasma as pm, tempfile, os
    >>> with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
    ...     _ = f.write("a\\n1\\n2\\n")
    ...     path = f.name
    >>> pm.read_csv(path).to_pydict()
    {'a': [1, 2]}
    >>> os.unlink(path)
    """
    return scan_csv(path).collect()


def read_parquet(path):
    """Read a Parquet file into a ``pyarrow.Table`` right away.

    >>> import plasma as pm, pyarrow as pa, pyarrow.parquet as pq, tempfile, os
    >>> with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as f:
    ...     path = f.name
    >>> _ = pq.write_table(pa.table({"a": [3]}), path)
    >>> pm.read_parquet(path).to_pydict()
    {'a': [3]}
    >>> os.unlink(path)
    """
    return scan_parquet(path).collect()
