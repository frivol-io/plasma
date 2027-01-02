import contextlib
import ctypes
import json
import os
import re
import sys

from plasma import _native
from plasma._delta import DeltaTable, is_delta_path
from plasma._progress import Tracker

_SCHEMA_SLOTS = 9
_ARRAY_SLOTS = 10
_SCHEMA_NAME = 1
_SCHEMA_CHILD_COUNT = 4
_SCHEMA_CHILDREN = 5
_SCHEMA_RELEASE = 7
_ARRAY_RELEASE = 8
_RELEASE = ctypes.CFUNCTYPE(None, ctypes.c_void_p)
_ERROR_BYTES = 4096
_MISSING_TABLE = re.compile(r"table (\S+) does not exist")
_TOKENS = re.compile(r"'(?:[^']|'')*'|\"((?:[^\"]|\"\")*)\"|--[^\n]*|/\*.*?\*/|([A-Za-z_][A-Za-z0-9_]*)", re.S)


class SqlError(ValueError):
    """A query that Plasma refused or could not finish.

    The message says what went wrong and what to do about it.

    >>> import plasma as pm
    >>> try:
    ...     pm.sql("SELEC 1")
    ... except pm.SqlError as e:
    ...     print(str(e).startswith("syntax error"))
    True
    """


class Result:
    """The rows of a query, as returned by :func:`sql`.

    Convert them with :meth:`to_arrow` or :meth:`to_pandas`, read them one batch at a time with
    :meth:`to_reader`, or pass the result to another :func:`sql` call as a table. Plasma hands out
    each batch once: after :meth:`to_reader` or ``__arrow_c_stream__`` the rows are gone from the
    result, while :meth:`to_arrow` keeps them.

    >>> import plasma as pm
    >>> r = pm.sql("SELECT 1 AS one, 'a' AS letter")
    >>> r.num_rows, r.columns
    (1, ['one', 'letter'])
    """

    def __init__(self, handle: int, tracker=None, lock=None):
        """Take ownership of a result handle from ``plasma_sql_open``; :func:`sql` makes these.

        >>> import plasma as pm
        >>> isinstance(pm.sql("SELECT 1"), pm.Result)
        True
        """
        self._handle = handle
        self._tracker = tracker
        self._lock = lock or contextlib.nullcontext()
        self._table = None
        self._read = False

    @property
    def num_rows(self) -> int:
        """How many rows the query returned.

        >>> import plasma as pm
        >>> pm.sql("SELECT 1 WHERE false").num_rows
        0
        """
        if self._table is not None:
            return self._table.num_rows
        rows = ctypes.c_uint64()
        with self._lock, self._shown():
            _engine("plasma_result_rows", self._handle, ctypes.byref(rows))
        return rows.value

    @property
    def columns(self) -> list[str]:
        """The names of the result's columns, in order.

        >>> import plasma as pm
        >>> pm.sql("SELECT 2 AS x, 3 AS y").columns
        ['x', 'y']
        """
        if self._table is not None:
            return self._table.column_names
        schema = self._export_schema()
        try:
            children = ctypes.cast(schema[_SCHEMA_CHILDREN], ctypes.POINTER(ctypes.c_uint64))
            names = []
            for i in range(schema[_SCHEMA_CHILD_COUNT]):
                child = ctypes.cast(children[i], ctypes.POINTER(ctypes.c_uint64))
                names.append(ctypes.string_at(child[_SCHEMA_NAME]).decode())
            return names
        finally:
            _release(schema, _SCHEMA_RELEASE)

    def to_arrow(self):
        """The rows as a ``pyarrow.Table``. Needs pyarrow.

        >>> import plasma as pm
        >>> pm.sql("SELECT 1 AS one").to_arrow().to_pydict()
        {'one': [1]}
        """
        if self._table is None:
            with self._shown():
                self._table = self.to_reader().read_all()
            with self._lock:
                self._close()
        return self._table

    def to_reader(self):
        """The rows as a ``pyarrow.RecordBatchReader`` that takes one batch at a time from Plasma.
        Needs pyarrow. The rows can be read once.

        >>> import plasma as pm
        >>> reader = pm.sql("SELECT 1 AS one").to_reader()
        >>> [b.num_rows for b in reader]
        [1]
        """
        pa = _pyarrow("to_reader()")
        if self._table is not None:
            return pa.RecordBatchReader.from_batches(self._table.schema, self._table.to_batches())
        if self._read:
            raise SqlError("the rows of this result have been read already; call to_arrow() first to keep them")
        self._read = True
        exported = self._export_schema()
        schema = pa.Schema._import_from_c(ctypes.addressof(exported))
        return pa.RecordBatchReader.from_batches(schema, self._batches(pa, schema))

    def __arrow_c_stream__(self, requested_schema=None):
        """Export the rows through the Arrow PyCapsule interface, one batch at a time. Needs pyarrow.

        >>> import plasma as pm
        >>> import pyarrow as pa
        >>> pa.table(pm.sql("SELECT 1 AS one")).to_pydict()
        {'one': [1]}
        """
        return self.to_reader().__arrow_c_stream__(requested_schema)

    def to_pandas(self):
        """The rows as a ``pandas.DataFrame``. Needs pyarrow and pandas.

        >>> import plasma as pm
        >>> pm.sql("SELECT 1 AS one").to_pandas()["one"].tolist()
        [1]
        """
        return self.to_arrow().to_pandas()

    def __repr__(self) -> str:
        """A short description: rows and column names.

        >>> import plasma as pm
        >>> pm.sql("SELECT 1 AS one")
        <plasma.Result: 1 row, columns one>
        """
        rows = self.num_rows
        return f"<plasma.Result: {rows} row{'' if rows == 1 else 's'}, columns {', '.join(self.columns)}>"

    def _export_schema(self):
        lib = _native.library()
        schema = (ctypes.c_uint64 * _SCHEMA_SLOTS)()
        with self._lock:
            _engine(
                "plasma_result_schema",
                self._handle,
                ctypes.addressof(schema),
                _address(lib.plasma_arrow_release_schema),
                _address(lib.plasma_arrow_release_array),
            )
        return schema

    def _batches(self, pa, schema):
        lib = _native.library()
        more = ctypes.c_bool()
        while True:
            array = (ctypes.c_uint64 * _ARRAY_SLOTS)()
            with self._lock:
                _engine(
                    "plasma_result_next",
                    self._handle,
                    ctypes.addressof(array),
                    _address(lib.plasma_arrow_release_schema),
                    _address(lib.plasma_arrow_release_array),
                    ctypes.byref(more),
                )
            if not more.value:
                return
            yield pa.RecordBatch._import_from_c(ctypes.addressof(array), schema)

    def _finish(self):
        """Run the rest of the query and keep its rows. If it fails, reading the result gives the error."""
        if self._handle:
            with contextlib.suppress(SqlError):
                _engine("plasma_result_rows", self._handle, ctypes.byref(ctypes.c_uint64()))

    def _shown(self):
        return self._tracker.shown() if self._tracker else contextlib.nullcontext()

    def _close(self):
        if self._handle:
            _native.call("plasma_result_close", self._handle)
            self._handle = 0
        if self._tracker:
            self._tracker.close()

    def __del__(self):
        self._close()


def sql(query: str, /, **tables) -> Result:
    """Run a SQL query on all cores and return its rows.

    Tables are found by name: first the keyword arguments, then the caller's local variables, then
    its global variables. A table is a ``pyarrow.Table`` or ``RecordBatch``, a ``pandas.DataFrame``,
    a :class:`Result`, or any object with ``__arrow_c_stream__``. A plasma :class:`DataFrame` or
    :class:`LazyFrame` is a table too; a LazyFrame is planned into the query like a view, so the
    frame and the query optimize and run together instead of the frame being collected first. A
    keyword argument may also be the path of a Parquet file (``.parquet``), a CSV file, or the
    folder of a Delta Lake table (the one with a ``_delta_log`` folder); use
    :class:`plasma.DeltaTable` for an older version or a time. Unquoted names in SQL are lower case,
    so a variable with capitals needs double quotes: ``FROM "Orders"``.

    Raises :class:`SqlError` if the query is refused or fails.

    >>> import plasma as pm
    >>> import pyarrow as pa
    >>> orders = pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
    >>> pm.sql("SELECT city, sum(qty) AS total FROM orders GROUP BY city ORDER BY city").to_arrow().to_pydict()
    {'city': ['Lima', 'Oslo'], 'total': [5, 5]}
    >>> lazy = pm.DataFrame({"a": [1, 2, 3]}).lazy().filter(pm.col("a") > 1)
    >>> pm.sql("SELECT sum(a) AS total FROM t", t=lazy).to_arrow().to_pydict()
    {'total': [5]}
    """
    caller = sys._getframe(1)
    found = dict(tables)
    for name in _names(query):
        if name in found:
            continue
        for scope in (caller.f_locals, caller.f_globals):
            if name in scope and _is_table(scope[name]):
                found[name] = scope[name]
                break
    try:
        return _run(query, found)
    except SqlError as e:
        missing = _MISSING_TABLE.match(str(e))
        if missing is None:
            raise
        raise SqlError(
            f"{e}. Plasma looked for `{missing.group(1)}` in the keyword arguments of pm.sql, then in the "
            "caller's local and global variables; pass it as a keyword argument or name a variable after it"
        ) from None


def run_script(script, /, *, dir: str = ".plasma", files=(), memory_limit: int = 0):
    """Run a .sql file statement by statement on one session and return the last statement's outcome.

    Unlike :func:`sql`, a script may contain CREATE VIEW, CREATE TABLE AS, INSERT and COPY: they run in
    order on one session rooted at ``dir``, so later statements see what earlier ones created. To run
    statements one by one, use :func:`connect`. The last
    statement's outcome is returned as a ``pyarrow.Table``: a query's rows, or one text row saying what a
    DDL/DML statement did. Needs pyarrow.

    >>> import plasma as pm
    >>> import pyarrow as pa, tempfile, os
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     path = os.path.join(tmp, "q.sql")
    ...     _ = open(path, "w").write("SELECT 1 AS one; SELECT 2 AS two;")
    ...     pm.run_script(path, dir=os.path.join(tmp, "data")).to_pydict()
    {'two': [2]}
    """
    pa = _pyarrow("run_script()")
    request = json.dumps({"script": os.fspath(script), "dir": dir, "files": list(files), "memory_limit": memory_limit}).encode()
    lib = _native.library()
    schema = (ctypes.c_uint64 * _SCHEMA_SLOTS)()
    array = (ctypes.c_uint64 * _ARRAY_SLOTS)()
    _engine("plasma_sql_script", request, len(request), ctypes.addressof(schema), ctypes.addressof(array), _address(lib.plasma_arrow_release_schema), _address(lib.plasma_arrow_release_array))
    sch = pa.Schema._import_from_c(ctypes.addressof(schema))
    batch = pa.RecordBatch._import_from_c(ctypes.addressof(array), sch)
    return pa.Table.from_batches([batch], schema=sch)


def _names(query: str) -> list[str]:
    names = []
    for match in _TOKENS.finditer(query):
        quoted, bare = match.group(1), match.group(2)
        name = quoted.replace('""', '"') if quoted is not None else bare
        if name and name not in names:
            names.append(name)
    return names


def _is_table(value) -> bool:
    if isinstance(value, (Result, DeltaTable)):
        return True
    kind = type(value)
    if (kind.__module__, kind.__name__) in {("pyarrow.lib", "Table"), ("pyarrow.lib", "RecordBatch"), ("pandas.core.frame", "DataFrame")}:
        return True
    return not isinstance(value, type) and hasattr(value, "__arrow_c_stream__")


def _run(query: str, tables: dict, session: int = 0, lock=None) -> Result:
    from plasma.frame import LazyFrame

    files = []
    delta = []
    names = []
    results = []
    exported = []
    frames = []
    blobs = []
    taken = set(tables)
    try:
        for name, value in tables.items():
            if isinstance(value, DeltaTable):
                delta.append(value._source(name))
            elif isinstance(value, (str, os.PathLike)):
                path = os.fspath(value)
                if is_delta_path(path):
                    delta.append({"name": name, "path": path})
                else:
                    files.append({"name": name, "path": path})
            elif isinstance(value, Result) and value._table is None:
                results.append({"name": name, "handle": value._handle})
            elif session == 0 and isinstance(value, LazyFrame):
                source = value._sql_source(name, taken)
                files.extend(source["files"])
                delta.extend(source["delta"])
                results.extend(source["results"])
                blobs.extend(source["blobs"])
                names.extend(source["tables"])
                exported.extend((schema, array, False) for schema, array in source["exported"])
                frames.append(source["frame"])
            elif _is_table(value):
                for schema, array in _export(value):
                    names.append(name)
                    exported.append((schema, array, True))
            else:
                raise TypeError(
                    f"table `{name}` is a {type(value).__name__}; pass a pyarrow Table or RecordBatch, a pandas "
                    "DataFrame, a plasma DataFrame or LazyFrame, a plasma Result, an object with __arrow_c_stream__, "
                    "a file path, or a plasma.DeltaTable"
                )
        return _call(query, files, delta, names, results, exported, session, lock, frames, blobs)
    finally:
        for schema, array, owned in exported:
            if owned:
                _release(array, _ARRAY_RELEASE)
                _release(schema, _SCHEMA_RELEASE)


def _call(query, files, delta, names, results, exported, session, lock, frames=(), blobs=()) -> Result:
    tracker = Tracker()
    fields = {"query": query, "files": files, "tables": names, "results": results, "progress": tracker.handle}
    fields |= {"session": session} if session else {"delta": delta}
    if frames:
        fields["frames"] = list(frames)
    if blobs:
        fields["blobs"] = list(blobs)
    request = json.dumps(fields).encode()
    count = len(exported)
    schemas = (ctypes.c_uint64 * count)(*[ctypes.addressof(s) for s, _, _ in exported])
    arrays = (ctypes.c_uint64 * count)(*[ctypes.addressof(a) for _, a, _ in exported])
    handle = ctypes.c_uint64()
    with tracker.shown():
        _engine("plasma_session_sql_open" if session else "plasma_sql_open", request, len(request), schemas, count, arrays, count, ctypes.byref(handle))
    return Result(handle.value, tracker, lock)


def _engine(name: str, *args) -> None:
    error = ctypes.create_string_buffer(_ERROR_BYTES)
    failed = _native.call(name, *args, error, len(error))
    if failed:
        raise SqlError(error.raw[:failed].decode(errors="replace"))


def _export(value):
    pa = _pyarrow("a table in memory")
    if isinstance(value, Result):
        value = value._table
    elif type(value).__module__.startswith("pandas"):
        value = pa.Table.from_pandas(value, preserve_index=False)
    elif not isinstance(value, (pa.Table, pa.RecordBatch)):
        value = pa.table(value)
    if isinstance(value, pa.Table):
        batches = value.to_batches() or [pa.RecordBatch.from_pylist([], schema=value.schema)]
    else:
        batches = [value]
    out = []
    for batch in batches:
        schema = (ctypes.c_uint64 * _SCHEMA_SLOTS)()
        array = (ctypes.c_uint64 * _ARRAY_SLOTS)()
        batch._export_to_c(ctypes.addressof(array), ctypes.addressof(schema))
        out.append((schema, array))
    return out


def _release(struct, slot):
    callback = struct[slot]
    if callback:
        _RELEASE(callback)(ctypes.addressof(struct))


def _address(fn) -> int:
    return ctypes.cast(fn, ctypes.c_void_p).value


def _pyarrow(needed_for: str):
    try:
        import pyarrow
    except ImportError:
        raise ImportError(f"{needed_for} needs pyarrow; install it with `pip install pyarrow`") from None
    return pyarrow
