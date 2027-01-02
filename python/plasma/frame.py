"""Dataframes: ``DataFrame`` (eager) and ``LazyFrame`` (lazy), run by the Blood engine.

A :class:`LazyFrame` builds a logical plan in Blood from expression trees; nothing is
translated to SQL. ``collect`` runs the plan on all cores and returns a :class:`DataFrame`.
Arrow and pandas are interop edges only: build frames with ``pm.DataFrame({...})``,
``pm.from_arrow`` or ``pm.from_pandas``, read them with ``to_arrow()``/``to_pandas()``, and hand
either frame to any Arrow tool through ``__arrow_c_stream__``.

>>> import plasma as pm
>>> orders = pm.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
>>> orders.lazy().filter(pm.col("qty") > 2).select(pm.col("city"), (pm.col("qty") * 2).alias("double")).sort(pm.col("double").desc()).collect().to_pylist()
[{'city': 'Lima', 'double': 10}, {'city': 'Oslo', 'double': 6}]
"""

import ctypes
import json
import os

from plasma import _native
from plasma._delta import DeltaTable
from plasma._plan import Plan
from plasma._progress import Tracker
from plasma._sql import (
    Result,
    SqlError,
    _ARRAY_RELEASE,
    _ARRAY_SLOTS,
    _ERROR_BYTES,
    _SCHEMA_CHILD_COUNT,
    _SCHEMA_CHILDREN,
    _SCHEMA_NAME,
    _SCHEMA_RELEASE,
    _SCHEMA_SLOTS,
    _address,
    _engine,
    _export,
    _pyarrow,
    _release,
)

_SOURCE = "frame_src"
_TAKEN = (
    "this DataFrame's rows were already taken by to_arrow(), to_pandas() or __arrow_c_stream__(); "
    "run the query again instead of reusing it"
)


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


class DataFrame:
    """An eager dataframe: the rows of a finished query, held in the engine's buffers.

    Build one from columns with :class:`DataFrame` itself, or get one from
    :meth:`LazyFrame.collect`. Arrow and pandas appear only when you ask for them:
    `to_arrow()`, `to_pandas()` and `__arrow_c_stream__()`.

    >>> import plasma as pm
    >>> df = pm.DataFrame({"city": ["Oslo", "Lima"], "qty": [2, 5]})
    >>> df.shape
    (2, 2)
    >>> df.columns
    ['city', 'qty']
    >>> df.to_pylist()
    [{'city': 'Oslo', 'qty': 2}, {'city': 'Lima', 'qty': 5}]
    """

    __slots__ = ("_schema", "_array", "_consumed")

    def __init__(self, data=None, *, _slots=None):
        """A frame from a dict of columns (``{"city": [...], "qty": [...]}``), a list of row
        dicts, a :class:`LazyFrame`, or anything Arrow can read: a pyarrow table, a pandas
        ``DataFrame``, another plasma ``DataFrame``, any object with ``__arrow_c_stream__``.

        >>> import plasma as pm
        >>> pm.DataFrame([{"a": 1}, {"a": 2}]).to_pylist()
        [{'a': 1}, {'a': 2}]
        """
        if _slots is not None:
            self._schema, self._array = _slots
            self._consumed = False
            return
        if isinstance(data, DataFrame):
            other = data
        elif isinstance(data, LazyFrame):
            other = data.collect()
        elif isinstance(data, (dict, list)):
            other = _frame_from_data(data).collect()
        elif data is None:
            raise TypeError("DataFrame() needs a dict of columns, a list of row dicts, a LazyFrame, or a pyarrow/pandas table")
        else:
            other = from_arrow(data).collect()
        self._schema, self._array = other._schema, other._array
        self._consumed = other._consumed
        other._consumed = True

    @property
    def columns(self) -> list:
        """The column names, in order.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1], "b": ["x"]}).columns
        ['a', 'b']
        """
        n = self._schema[_SCHEMA_CHILD_COUNT]
        children = ctypes.cast(self._schema[_SCHEMA_CHILDREN], ctypes.POINTER(ctypes.c_uint64))
        names = []
        for i in range(n):
            child = children[i]
            name_ptr = ctypes.c_uint64.from_address(child + 8 * _SCHEMA_NAME).value
            names.append(ctypes.c_char_p(name_ptr).value.decode() if name_ptr else f"column_{i}")
        return names

    @property
    def shape(self) -> tuple:
        """``(rows, columns)``.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1, 2, 3]}).shape
        (3, 1)
        """
        return (self._array[0], len(self.columns))

    def __len__(self) -> int:
        """The number of rows.

        >>> import plasma as pm
        >>> len(pm.DataFrame({"a": [1, 2]}))
        2
        """
        return self._array[0]

    def __repr__(self) -> str:
        rows, cols = self.shape
        return f"DataFrame: {rows} rows, {cols} columns {self.columns}"

    def _take_batch(self, needed_for: str):
        if self._consumed:
            raise SqlError(_TAKEN)
        pa = _pyarrow(needed_for)
        schema = pa.Schema._import_from_c(ctypes.addressof(self._schema))
        batch = pa.RecordBatch._import_from_c(ctypes.addressof(self._array), schema)
        self._consumed = True
        return pa, schema, batch

    def to_arrow(self):
        """The rows as a ``pyarrow.Table``; needs pyarrow. The table shares the engine's buffers
        (no copy), and taking it uses the frame up: call it once.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1]}).to_arrow().to_pydict()
        {'a': [1]}
        """
        pa, schema, batch = self._take_batch("to_arrow()")
        return pa.Table.from_batches([batch], schema=schema)

    def __arrow_c_stream__(self, requested_schema=None):
        """Export the rows through the Arrow PyCapsule interface; needs pyarrow. Any Arrow-based
        tool reads the frame this way — ``pa.table(df)``, ``pa.RecordBatchReader.from_stream(df)``,
        or passing it as a table to :func:`plasma.sql` — one batch at a time, without a copy.
        Reading the stream uses the frame up.

        >>> import plasma as pm
        >>> import pyarrow as pa
        >>> pa.table(pm.DataFrame({"a": [1, 2]})).to_pydict()
        {'a': [1, 2]}
        >>> pa.RecordBatchReader.from_stream(pm.DataFrame({"b": ["x"]})).read_all().to_pydict()
        {'b': ['x']}
        """
        pa, schema, batch = self._take_batch("__arrow_c_stream__()")
        reader = pa.RecordBatchReader.from_batches(schema, [batch])
        return reader.__arrow_c_stream__(requested_schema)

    def to_pandas(self):
        """The rows as a ``pandas.DataFrame``; needs pandas and pyarrow.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1, 2]}).to_pandas().to_dict("list")
        {'a': [1, 2]}
        """
        return self.to_arrow().to_pandas()

    def to_pylist(self) -> list:
        """The rows as a list of dicts, one per row.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1, 2], "b": ["x", "y"]}).to_pylist()
        [{'a': 1, 'b': 'x'}, {'a': 2, 'b': 'y'}]
        """
        return self.to_arrow().to_pylist()

    def head(self, n: int = 5) -> "DataFrame":
        """The first ``n`` rows as a new ``DataFrame``.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1, 2, 3]}).head(2).to_pylist()
        [{'a': 1}, {'a': 2}]
        """
        return self.lazy().head(n).collect()

    def lazy(self) -> "LazyFrame":
        """The same rows as a :class:`LazyFrame`, to keep chaining operations.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1, 2, 3]}).lazy().filter(pm.col("a") > 1).collect().to_pylist()
        [{'a': 2}, {'a': 3}]
        """
        if self._consumed:
            raise SqlError(_TAKEN)
        return LazyFrame([], [_SOURCE], [], [(self._schema, self._array)], [], [], _owner=self)

    def write_csv(self, path) -> None:
        """Write the frame to a CSV file with a header.

        >>> import plasma as pm, tempfile, os
        >>> df = pm.DataFrame({"a": [1, 2]})
        >>> with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as f:
        ...     path = f.name
        >>> df.write_csv(path)
        >>> pm.read_csv(path).to_pylist()
        [{'a': 1}, {'a': 2}]
        >>> os.unlink(path)
        """
        self.lazy().sink_csv(path)

    def write_parquet(self, path) -> None:
        """Write the frame to a Parquet file.

        >>> import plasma as pm, tempfile, os
        >>> df = pm.DataFrame({"a": [1, 2]})
        >>> with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as f:
        ...     path = f.name
        >>> df.write_parquet(path)
        >>> pm.read_parquet(path).to_pylist()
        [{'a': 1}, {'a': 2}]
        >>> os.unlink(path)
        """
        self.lazy().sink_parquet(path)

    def __del__(self):
        if not getattr(self, "_consumed", True):
            try:
                _release(self._array, _ARRAY_RELEASE)
                _release(self._schema, _SCHEMA_RELEASE)
            except Exception:
                pass


class _Exported(list):
    """Exported rows, released once no frame reads them any more."""

    def __del__(self):
        for schema, array in self:
            _release(array, _ARRAY_RELEASE)
            _release(schema, _SCHEMA_RELEASE)


class LazyFrame:
    """A lazy dataframe: operations build a plan in Blood; ``collect`` runs it.

    >>> import plasma as pm
    >>> f = pm.DataFrame({"a": [1, 2, 3], "b": [10, 20, 30]}).lazy()
    >>> f.filter(pm.col("a") > 1).select(pm.col("a"), pm.col("b")).collect().to_pylist()
    [{'a': 2, 'b': 20}, {'a': 3, 'b': 30}]
    """

    def __init__(self, files, tables, results, exported, ops, blobs=None, delta=None, _owner=None):
        """A frame over the named inputs with the ``ops`` to run; see :func:`from_arrow`.

        >>> import plasma as pm
        >>> len(pm.DataFrame({"a": [1]}).lazy()._ops)
        0
        """
        self._files = files
        self._tables = tables
        self._results = results
        self._exported = exported
        self._ops = ops
        self._blobs = blobs or []
        self._delta = delta or []
        self._owner = _owner

    def _with_op(self, op: dict) -> "LazyFrame":
        return LazyFrame(self._files, self._tables, self._results, self._exported, self._ops + [op], self._blobs, self._delta, _owner=self._owner)

    def _request(self, sink=None, explain=None, progress=0) -> bytes:
        req = {
            "source": _SOURCE,
            "ops": self._ops,
            "files": self._files,
            "delta": self._delta,
            "tables": self._tables,
            "results": self._results,
            "blobs": self._blobs,
            "progress": progress,
        }
        if sink is not None:
            req["sink"] = sink
        if explain is not None:
            req["explain"] = explain
        return json.dumps(req).encode()

    def _inputs(self):
        exported = self._exported
        if any(not array[_ARRAY_RELEASE] for _, array in exported):
            raise SqlError(_TAKEN)
        count = len(exported)
        schemas = (ctypes.c_uint64 * count)(*[ctypes.addressof(s) for s, _ in exported])
        arrays = (ctypes.c_uint64 * count)(*[ctypes.addressof(a) for _, a in exported])
        return schemas, arrays, count

    def _sql_source(self, name: str, taken: set) -> dict:
        """The frame as a table `name` of a SQL request, planned into the query instead of
        collected: its plan, and the inputs the plan reads. Every input name that clashes with
        the `taken` names of the request is renamed, in the plan and in the inputs alike, and
        added to `taken`. The exported batches stay owned by the frame."""
        if any(not array[_ARRAY_RELEASE] for _, array in self._exported):
            raise SqlError(_TAKEN)
        renamed = {}

        def _renamed(old: str) -> str:
            new = renamed.get(old)
            if new is None:
                new = old
                suffix = 2
                while new in taken:
                    new = f"{old}_{suffix}"
                    suffix += 1
                renamed[old] = new
                taken.add(new)
            return new

        def _ops(ops: list) -> list:
            return [
                {"join": {**op["join"], "source": _renamed(op["join"]["source"]), "ops": _ops(op["join"]["ops"])}} if "join" in op else op
                for op in ops
            ]

        return {
            "frame": {"name": name, "source": _renamed(_SOURCE), "ops": _ops(self._ops)},
            "files": [{**f, "name": _renamed(f["name"])} for f in self._files],
            "delta": [{**d, "name": _renamed(d["name"])} for d in self._delta],
            "results": [{**r, "name": _renamed(r["name"])} for r in self._results],
            "blobs": [{**b, "name": _renamed(b["name"])} for b in self._blobs],
            "tables": [_renamed(t) for t in self._tables],
            "exported": list(self._exported),
        }

    def _call(self, name: str, sink=None):
        tracker = Tracker()
        try:
            with tracker.shown():
                return self._run(name, self._request(sink, progress=tracker.handle))
        finally:
            tracker.close()

    def _run(self, name: str, request: bytes):
        schemas, arrays, count = self._inputs()
        if name == "plasma_frame":
            lib = _native.library()
            out_schema = (ctypes.c_uint64 * _SCHEMA_SLOTS)()
            out_array = (ctypes.c_uint64 * _ARRAY_SLOTS)()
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
            return out_schema, out_array
        _engine("plasma_frame_sink", request, len(request), schemas, count, arrays, count)
        return None

    def select(self, *exprs) -> "LazyFrame":
        """Compute columns: expressions, each ``expr.alias("name")`` for a name.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1]}).lazy().select((pm.col("a") + 1).alias("b")).collect().to_pylist()
        [{'b': 2}]
        """
        return self._with_op({"select": [_named(e) for e in exprs]})

    def with_columns(self, *exprs) -> "LazyFrame":
        """Keep all columns and add the expressions, each ``expr.alias("name")`` for a name. An
        expression with the name of a column takes its place.

        >>> import plasma as pm
        >>> f = pm.DataFrame({"a": [1], "b": [2]}).lazy()
        >>> f.with_columns((pm.col("a") + 1).alias("a"), pm.lit(0).alias("c")).collect().to_pylist()
        [{'a': 2, 'b': 2, 'c': 0}]
        """
        return self._with_op({"with_columns": [_named(e) for e in exprs]})

    def join(self, other, on=None, how: str = "inner", *, suffix: str = "_right") -> "LazyFrame":
        """Join the rows of ``other``, a frame, that have equal values in the columns ``on``: a name
        or a list of names that both frames have.

        ``how`` is ``"inner"``, ``"left"``, ``"right"``, ``"full"``, ``"semi"`` (rows of this frame
        with a match), ``"anti"`` (rows without one) or ``"cross"`` (every pair of rows, without
        ``on``). The columns ``on`` come first in the result. ``suffix`` goes behind the name of any
        other column of ``other`` that this frame also has.

        >>> import plasma as pm
        >>> orders = pm.DataFrame({"id": [1, 2], "city": ["Oslo", "Lima"]}).lazy()
        >>> lines = pm.DataFrame({"id": [1, 1], "qty": [5, 3]}).lazy()
        >>> orders.join(lines, on="id").sort(pm.col("qty")).collect().to_pylist()
        [{'id': 1, 'city': 'Oslo', 'qty': 3}, {'id': 1, 'city': 'Oslo', 'qty': 5}]
        >>> orders.join(lines, on="id", how="anti").collect().to_pylist()
        [{'id': 2, 'city': 'Lima'}]
        """
        if isinstance(other, DataFrame):
            other = other.lazy()
        if not isinstance(other, LazyFrame):
            raise TypeError(f"join() needs a LazyFrame or DataFrame, not {type(other).__name__}; wrap the data in pm.DataFrame(...)")
        on = [] if on is None else [on] if isinstance(on, str) else on
        if not isinstance(on, (list, tuple)) or not all(isinstance(name, str) for name in on):
            raise TypeError('join() takes column names in on, like on="id" or on=["id", "day"]')
        return self._joined(other, {"on": on, "how": how, "suffix": suffix})

    def _joined(self, other: "LazyFrame", join: dict) -> "LazyFrame":
        # Both frames call their table `frame_src`, so the tables of `other` get new names, except
        # those that this frame also reads.
        names = {}
        taken = {t["name"] for t in self._files + self._results + self._blobs + self._delta} | set(self._tables)

        def _renamed(name):
            number = 2
            while f"{_SOURCE}_{number}" in taken:
                number += 1
            names[name] = name if name not in taken else f"{_SOURCE}_{number}"
            taken.add(names[name])
            return names[name]

        def _merged(mine, theirs):
            out = list(mine)
            for table in theirs:
                same = next((t["name"] for t in mine if {**t, "name": ""} == {**table, "name": ""}), None)
                if same is None:
                    out.append({**table, "name": _renamed(table["name"])})
                else:
                    names[table["name"]] = same
            return out

        tables, exported = list(self._tables), list(self._exported)
        for name, (schema, array) in zip(other._tables, other._exported):
            same = next((t for t, e in zip(self._tables, self._exported) if e[1] is array), None)
            if same is None:
                tables.append(_renamed(name))
                exported.append((schema, array))
            else:
                names[name] = same
        files, results = _merged(self._files, other._files), _merged(self._results, other._results)
        blobs, delta = _merged(self._blobs, other._blobs), _merged(self._delta, other._delta)

        def _moved(ops):
            return [
                {"join": {**op["join"], "source": names[op["join"]["source"]], "ops": _moved(op["join"]["ops"])}} if "join" in op else op
                for op in ops
            ]

        op = {"join": {**join, "source": names[_SOURCE], "ops": _moved(other._ops)}}
        return LazyFrame(files, tables, results, exported, self._ops + [op], blobs, delta, _owner=(self._owner, other._owner))

    def filter(self, condition) -> "LazyFrame":
        """Keep the rows for which the condition is true.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1, 2, 3]}).lazy().filter(pm.col("a") >= 2).collect().to_pylist()
        [{'a': 2}, {'a': 3}]
        """
        return self._with_op({"filter": _expr(condition)._d})

    def sort(self, *keys, descending: bool = False) -> "LazyFrame":
        """Sort by expressions; ``expr.desc()`` or ``descending=True`` sorts descending.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [2, 1]}).lazy().sort(pm.col("a")).collect().to_pylist()
        [{'a': 1}, {'a': 2}]
        """
        out = []
        for k in keys:
            if isinstance(k, Desc):
                out.append({"expr": k.expr._d, "desc": True})
            else:
                out.append({"expr": _expr(k)._d, "desc": descending})
        return self._with_op({"sort": out})

    def limit(self, count: int, offset: int = 0) -> "LazyFrame":
        """At most ``count`` rows, after skipping ``offset``.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1, 2, 3]}).lazy().limit(1, offset=1).collect().to_pylist()
        [{'a': 2}]
        """
        return self._with_op({"limit": count, "offset": offset})

    def head(self, n: int = 5) -> "LazyFrame":
        """The first ``n`` rows.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1, 2, 3]}).lazy().head(2).collect().to_pylist()
        [{'a': 1}, {'a': 2}]
        """
        return self.limit(n)

    def group_by(self, *keys) -> "Grouped":
        """Group by expressions; then ``agg`` computes one row per group.

        >>> import plasma as pm
        >>> t = pm.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]}).lazy()
        >>> t.group_by(pm.col("city")).agg(pm.sum(pm.col("qty")).alias("total")).sort(pm.col("city")).collect().to_pylist()
        [{'city': 'Lima', 'total': 5}, {'city': 'Oslo', 'total': 5}]
        """
        return Grouped(self, [_expr(k) for k in keys])

    def collect(self) -> DataFrame:
        """Run the plan on all cores and return a :class:`DataFrame`.

        >>> import plasma as pm
        >>> df = pm.DataFrame({"a": [1]}).lazy().collect()
        >>> isinstance(df, pm.DataFrame) and df.to_pylist()
        [{'a': 1}]
        """
        return DataFrame(_slots=self._call("plasma_frame"))

    def to_arrow(self):
        """Run the frame and return its rows as a ``pyarrow.Table``; needs pyarrow. The table
        shares the engine's buffers (no copy).

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1, 2]}).lazy().filter(pm.col("a") > 1).to_arrow().to_pydict()
        {'a': [2]}
        """
        return self.collect().to_arrow()

    def __arrow_c_stream__(self, requested_schema=None):
        """Run the frame and export its rows through the Arrow PyCapsule interface; needs
        pyarrow. Any Arrow-based tool reads the frame this way — ``pa.table(lf)`` or
        ``pa.RecordBatchReader.from_stream(lf)`` — one batch at a time, without a copy.

        >>> import plasma as pm
        >>> import pyarrow as pa
        >>> pa.table(pm.DataFrame({"a": [1, 2]}).lazy()).to_pydict()
        {'a': [1, 2]}
        """
        return self.collect().__arrow_c_stream__(requested_schema)

    def to_pandas(self):
        """Run the frame and return its rows as a ``pandas.DataFrame``; needs pandas and pyarrow.

        >>> import plasma as pm
        >>> pm.DataFrame({"a": [1, 2]}).lazy().to_pandas().to_dict("list")
        {'a': [1, 2]}
        """
        return self.to_arrow().to_pandas()

    def explain(self, analyze: bool = False, format: str = "text") -> str:
        """The plans of this frame, without running it: the same output as SQL ``EXPLAIN`` of the same
        query. ``format`` is ``"text"`` (the default) or ``"json"``, a versioned JSON document with the
        same parts as fields. With ``analyze=True`` the frame also runs, and the output then has an
        ``Execution`` part that says what the run produced: the result rows, the bytes spilled to disk,
        and what each scan of a Parquet file read and skipped. After it, an ``Operators`` part says how
        many rows each step returned, how long it took and how much memory was reserved.

        Explaining does not run the frame (unless ``analyze=True``) and does not use it up, so
        ``collect`` still works afterwards.

        >>> import plasma as pm
        >>> lf = pm.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]}).lazy().filter(pm.col("qty") > 2)
        >>> print(lf.explain())
        Logical plan
          Filter t.qty > CAST(2 AS bigint)
            Scan frame_src (city, qty)
        <BLANKLINE>
        Optimized plan
          Filter t.qty > CAST(2 AS bigint) [2 rows]
            Scan frame_src (city, qty), may skip unless t.qty > CAST(2 AS bigint) [3 rows]
        <BLANKLINE>
        Physical plan
          Pipeline 1 [3 rows, 1 morsel]
            Result
              Filter t.qty > CAST(2 AS bigint)
                Scan frame_src (city, qty), may skip unless t.qty > CAST(2 AS bigint)
        <BLANKLINE>
        >>> print(lf.explain(analyze=True).split("Execution")[1])  # doctest: +ELLIPSIS
        <BLANKLINE>
          Result rows: 2
          Spilled bytes: 0
        <BLANKLINE>
        Operators
          Pipeline 1 [time ... ms, memory ... bytes]
            Result [rows in 2, time ... ms, finish ... ms]
              Filter t.qty > CAST(2 AS bigint) [rows 2, time ... ms]
                Scan frame_src (city, qty), may skip unless t.qty > CAST(2 AS bigint) [rows 3, time ... ms]
        <BLANKLINE>
        >>> import json
        >>> doc = json.loads(lf.explain(format="json"))
        >>> doc["version"], [p["title"] for p in doc["parts"]]
        (2, ['Logical plan', 'Optimized plan', 'Physical plan'])
        >>> lf.explain(format="yaml")
        Traceback (most recent call last):
          ...
        ValueError: format is 'yaml'; use 'text' or 'json'
        """
        if format not in ("text", "json"):
            raise ValueError(f"format is {format!r}; use 'text' or 'json'")
        if not isinstance(analyze, bool):
            raise TypeError(f"analyze is {analyze!r}; use True or False")
        request = self._request(explain={"analyze": analyze, "format": format})
        schemas, arrays, count = self._inputs()
        error = ctypes.create_string_buffer(_ERROR_BYTES)
        size = 1 << 20
        while True:
            out = ctypes.create_string_buffer(size)
            needed = _native.call(
                "plasma_frame_explain",
                request,
                len(request),
                schemas,
                count,
                arrays,
                count,
                out,
                size,
                error,
                len(error),
            )
            if needed == 0:
                raise SqlError(error.value.decode(errors="replace"))
            if needed <= size:
                return out.raw[:needed].decode()
            size = needed

    def plan(self, analyze: bool = False) -> Plan:
        """The plan of this frame as an object that a notebook draws. With ``analyze=True`` the frame also runs,
        and the drawing shows the rows and the time of each step. ``Plan.write_trace`` saves those times for
        Perfetto. Like :meth:`explain`, this does not use the frame up.

        >>> import plasma as pm
        >>> plan = pm.DataFrame({"a": [1, 2]}).lazy().plan(analyze=True)
        >>> [step["operator"] for step in plan.data["execution"]["pipelines"][0]["operators"]]
        ['Scan frame_src (a)', 'Result']
        """
        return Plan(json.loads(self.explain(analyze=analyze, format="json")))

    def sink_csv(self, path) -> None:
        """Write the result to a CSV file with a header, batch by batch.

        >>> import plasma as pm, tempfile, os
        >>> with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as f:
        ...     path = f.name
        >>> pm.DataFrame({"a": [1, 2]}).lazy().sink_csv(path)
        >>> pm.read_csv(path).to_pylist()
        [{'a': 1}, {'a': 2}]
        >>> os.unlink(path)
        """
        self._call("plasma_frame_sink", sink={"kind": "csv", "path": os.fspath(path)})

    def sink_parquet(self, path) -> None:
        """Write the result to a Parquet file, batch by batch.

        >>> import plasma as pm, tempfile, os
        >>> with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as f:
        ...     path = f.name
        >>> pm.DataFrame({"a": [1, 2]}).lazy().sink_parquet(path)
        >>> pm.read_parquet(path).to_pylist()
        [{'a': 1}, {'a': 2}]
        >>> os.unlink(path)
        """
        self._call("plasma_frame_sink", sink={"kind": "parquet", "path": os.fspath(path)})


class Grouped:
    """A frame with its group keys, from :meth:`LazyFrame.group_by`; call ``agg``.

    >>> import plasma as pm
    >>> pm.DataFrame({"g": ["a", "a", "b"], "v": [1, 2, 3]}).lazy().group_by(pm.col("g")).agg(pm.count().alias("n")).sort(pm.col("g")).collect().to_pylist()
    [{'g': 'a', 'n': 2}, {'g': 'b', 'n': 1}]
    """

    def __init__(self, frame: LazyFrame, keys):
        """The ``frame`` and its group key ``keys``; call :meth:`agg`.

        >>> import plasma as pm
        >>> g = pm.DataFrame({"g": ["a"], "v": [1]}).lazy().group_by(pm.col("g"))
        >>> g.agg(pm.count().alias("n")).collect().to_pylist()
        [{'g': 'a', 'n': 1}]
        """
        self._frame = frame
        self._keys = keys

    def agg(self, *exprs) -> LazyFrame:
        """One row per group: the keys and the aggregate expressions, each aliased.

        >>> import plasma as pm
        >>> pm.DataFrame({"g": ["a", "a"], "v": [1, 2]}).lazy().group_by(pm.col("g")).agg(pm.max(pm.col("v")).alias("m")).collect().to_pylist()
        [{'g': 'a', 'm': 2}]
        """
        op = {
            "groups": [_named(k) for k in self._keys],
            "aggs": [_named(e) for e in exprs],
        }
        return self._frame._with_op({"agg": op})


def _frame_from_data(data) -> LazyFrame:
    if isinstance(data, list):
        if not data or not all(isinstance(r, dict) for r in data):
            raise TypeError("a list of row dicts, like [{\"a\": 1}, {\"a\": 2}], or a dict of columns")
        keys = list(data[0].keys())
        data = {k: [row.get(k) for row in data] for k in keys}
    if not isinstance(data, dict) or not data:
        raise TypeError("DataFrame needs a non-empty dict of columns, like {\"a\": [1, 2]}")
    keys = list(data.keys())
    columns = [list(v) for v in data.values()]
    n = len(columns[0])
    if any(len(c) != n for c in columns):
        raise ValueError("the columns have different lengths; every column needs the same number of rows")
    for c in columns:
        for v in c:
            if v is not None and not isinstance(v, (bool, int, float, str)):
                raise TypeError(f"column value {v!r} is a {type(v).__name__}; pass scalars (null, bool, int, float, str) or use from_arrow for nested data")
    lines = [json.dumps({k: c[i] for k, c in zip(keys, columns)}, separators=(",", ":")) for i in range(n)]
    blob = {"name": _SOURCE, "format": "ndjson", "data": "\n".join(lines) + ("\n" if lines else "")}
    return LazyFrame([], [], [], [], [], [blob])


def from_arrow(table) -> LazyFrame:
    """A lazy frame over anything Arrow can read: a ``pyarrow.Table`` or ``RecordBatch``, a
    pandas ``DataFrame``, a plasma ``DataFrame`` or ``Result``, or any object with
    ``__arrow_c_stream__``.

    >>> import plasma as pm, pyarrow as pa
    >>> pm.from_arrow(pa.table({"a": [1, 2]})).collect().shape
    (2, 1)
    >>> pm.from_arrow(pm.DataFrame({"a": [3]})).collect().to_pylist()
    [{'a': 3}]
    """
    pa = _pyarrow("from_arrow()")
    if isinstance(table, Result):
        table = table.to_arrow()
    elif type(table).__module__.startswith("pandas"):
        table = pa.Table.from_pandas(table, preserve_index=False)
    elif not isinstance(table, (pa.Table, pa.RecordBatch)):
        table = pa.table(table)
    if isinstance(table, pa.Table) and len(table.to_batches()) > 1:
        # plasma_frame takes one batch per table name, so a multi-batch table arrives as one batch
        table = table.combine_chunks()
    exported = _Exported(_export(table))
    return LazyFrame([], [_SOURCE] * len(exported), [], exported, [], [], _owner=exported)


def from_pandas(df) -> LazyFrame:
    """A lazy frame over a pandas ``DataFrame``.

    >>> import plasma as pm
    >>> import pandas as pd
    >>> pm.from_pandas(pd.DataFrame({"a": [1, 2]})).collect().shape
    (2, 1)
    """
    pa = _pyarrow("a pandas DataFrame")
    return from_arrow(pa.Table.from_pandas(df, preserve_index=False))


def scan_csv(path) -> LazyFrame:
    """A lazy frame over a CSV file; the header names the columns and types are inferred.

    >>> import plasma as pm, tempfile, os
    >>> with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
    ...     _ = f.write("city,qty\\nOslo,2\\nLima,5\\n")
    ...     path = f.name
    >>> pm.scan_csv(path).filter(pm.col("qty") > 2).collect().to_pylist()
    [{'city': 'Lima', 'qty': 5}]
    >>> os.unlink(path)
    """
    return LazyFrame([{"name": _SOURCE, "path": os.fspath(path)}], [], [], [], [], [])


def scan_parquet(path) -> LazyFrame:
    """A lazy frame over a Parquet file.

    >>> import plasma as pm, pyarrow as pa, pyarrow.parquet as pq, tempfile, os
    >>> with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as f:
    ...     path = f.name
    >>> _ = pq.write_table(pa.table({"a": [1, 2]}), path)
    >>> pm.scan_parquet(path).collect().to_pylist()
    [{'a': 1}, {'a': 2}]
    >>> os.unlink(path)
    """
    return LazyFrame([{"name": _SOURCE, "path": os.fspath(path)}], [], [], [], [], [])


def scan_delta(path, *, version: int | None = None, at=None) -> LazyFrame:
    """A lazy frame over a Delta Lake table: its folder with the ``_delta_log`` in it.

    ``version`` reads an older commit, ``at`` the newest one committed at that time (a ``datetime`` or
    an RFC 3339 string). Without either, the newest version is read. The scan applies deletion vectors,
    column mapping and partition values of the log, and skips the files that the log's partition values
    and statistics rule out.

    >>> import plasma as pm, pyarrow as pa, pyarrow.parquet as pq, json, os, tempfile
    >>> with tempfile.TemporaryDirectory() as d:
    ...     table = os.path.join(d, "events")
    ...     os.makedirs(os.path.join(table, "_delta_log"))
    ...     _ = pq.write_table(pa.table({"id": [1, 2], "city": ["Oslo", "Lima"]}), os.path.join(table, "part-0.parquet"))
    ...     schema = {"type": "struct", "fields": [{"name": "id", "type": "long", "nullable": False}, {"name": "city", "type": "string", "nullable": True}]}
    ...     size = os.path.getsize(os.path.join(table, "part-0.parquet"))
    ...     log = [
    ...         {"protocol": {"minReaderVersion": 1, "minWriterVersion": 2}},
    ...         {"metaData": {"id": "t", "format": {"provider": "parquet", "options": {}}, "schemaString": json.dumps(schema), "partitionColumns": [], "configuration": {}, "createdTime": 0}},
    ...         {"add": {"path": "part-0.parquet", "partitionValues": {}, "size": size, "modificationTime": 0, "dataChange": True}},
    ...     ]
    ...     with open(os.path.join(table, "_delta_log", "00000000000000000000.json"), "w") as f:
    ...         for action in log:
    ...             _ = f.write(json.dumps(action) + "\\n")
    ...     pm.scan_delta(table).filter(pm.col("id") > 1).collect().to_pylist()
    [{'id': 2, 'city': 'Lima'}]
    """
    return LazyFrame([], [], [], [], [], delta=[DeltaTable(path, version=version, at=at)._source(_SOURCE)])


def read_delta(path, *, version: int | None = None, at=None) -> DataFrame:
    """Read a Delta Lake table into a ``DataFrame`` right away; see :func:`scan_delta`.

    >>> import plasma as pm, pyarrow as pa, pyarrow.parquet as pq, json, os, tempfile
    >>> with tempfile.TemporaryDirectory() as d:
    ...     table = os.path.join(d, "events")
    ...     os.makedirs(os.path.join(table, "_delta_log"))
    ...     _ = pq.write_table(pa.table({"id": [1, 2]}), os.path.join(table, "part-0.parquet"))
    ...     schema = {"type": "struct", "fields": [{"name": "id", "type": "long", "nullable": False}]}
    ...     size = os.path.getsize(os.path.join(table, "part-0.parquet"))
    ...     log = [
    ...         {"protocol": {"minReaderVersion": 1, "minWriterVersion": 2}},
    ...         {"metaData": {"id": "t", "format": {"provider": "parquet", "options": {}}, "schemaString": json.dumps(schema), "partitionColumns": [], "configuration": {}, "createdTime": 0}},
    ...         {"add": {"path": "part-0.parquet", "partitionValues": {}, "size": size, "modificationTime": 0, "dataChange": True}},
    ...     ]
    ...     with open(os.path.join(table, "_delta_log", "00000000000000000000.json"), "w") as f:
    ...         for action in log:
    ...             _ = f.write(json.dumps(action) + "\\n")
    ...     pm.read_delta(table).to_pylist()
    [{'id': 1}, {'id': 2}]
    """
    return scan_delta(path, version=version, at=at).collect()


def read_csv(path) -> DataFrame:
    """Read a CSV file into a ``DataFrame`` right away.

    >>> import plasma as pm, tempfile, os
    >>> with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
    ...     _ = f.write("a\\n1\\n2\\n")
    ...     path = f.name
    >>> pm.read_csv(path).to_pylist()
    [{'a': 1}, {'a': 2}]
    >>> os.unlink(path)
    """
    return scan_csv(path).collect()


def read_parquet(path) -> DataFrame:
    """Read a Parquet file into a ``DataFrame`` right away.

    >>> import plasma as pm, pyarrow as pa, pyarrow.parquet as pq, tempfile, os
    >>> with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as f:
    ...     path = f.name
    >>> _ = pq.write_table(pa.table({"a": [3]}), path)
    >>> pm.read_parquet(path).to_pylist()
    [{'a': 3}]
    >>> os.unlink(path)
    """
    return scan_parquet(path).collect()


def write_csv(data, path) -> None:
    """Write a frame to a CSV file with a header: a ``DataFrame``, ``LazyFrame``, dict of columns,
    or pyarrow/pandas table.

    >>> import plasma as pm, tempfile, os
    >>> with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as f:
    ...     path = f.name
    >>> pm.write_csv({"a": [1, 2]}, path)
    >>> pm.read_csv(path).to_pylist()
    [{'a': 1}, {'a': 2}]
    >>> os.unlink(path)
    """
    _as_lazy(data).sink_csv(path)


def write_parquet(data, path) -> None:
    """Write a frame to a Parquet file: a ``DataFrame``, ``LazyFrame``, dict of columns, or
    pyarrow/pandas table.

    >>> import plasma as pm, tempfile, os
    >>> with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as f:
    ...     path = f.name
    >>> pm.write_parquet({"a": [1, 2]}, path)
    >>> pm.read_parquet(path).to_pylist()
    [{'a': 1}, {'a': 2}]
    >>> os.unlink(path)
    """
    _as_lazy(data).sink_parquet(path)


def _as_lazy(data) -> LazyFrame:
    if isinstance(data, LazyFrame):
        return data
    return DataFrame(data).lazy()
