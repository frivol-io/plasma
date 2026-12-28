import ctypes
import json
import os
import re
import sys

from plasma import _native

_SCHEMA_SLOTS = 9
_ARRAY_SLOTS = 10
_SCHEMA_NAME = 1
_SCHEMA_CHILD_COUNT = 4
_SCHEMA_CHILDREN = 5
_SCHEMA_RELEASE = 7
_ARRAY_LENGTH = 0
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

    Convert them with :meth:`to_arrow` or :meth:`to_pandas`, or pass the result to another
    :func:`sql` call as a table.

    >>> import plasma as pm
    >>> r = pm.sql("SELECT 1 AS one, 'a' AS letter")
    >>> r.num_rows, r.columns
    (1, ['one', 'letter'])
    """

    def __init__(self, schema, array):
        """Take ownership of an exported Arrow schema and array; :func:`sql` makes these.

        >>> import plasma as pm
        >>> isinstance(pm.sql("SELECT 1"), pm.Result)
        True
        """
        self._schema = schema
        self._array = array
        self._table = None

    @property
    def num_rows(self) -> int:
        """How many rows the query returned.

        >>> import plasma as pm
        >>> pm.sql("SELECT 1 WHERE false").num_rows
        0
        """
        if self._table is not None:
            return self._table.num_rows
        return self._array[_ARRAY_LENGTH]

    @property
    def columns(self) -> list[str]:
        """The names of the result's columns, in order.

        >>> import plasma as pm
        >>> pm.sql("SELECT 2 AS x, 3 AS y").columns
        ['x', 'y']
        """
        if self._table is not None:
            return self._table.column_names
        children = ctypes.cast(self._schema[_SCHEMA_CHILDREN], ctypes.POINTER(ctypes.c_uint64))
        names = []
        for i in range(self._schema[_SCHEMA_CHILD_COUNT]):
            child = ctypes.cast(children[i], ctypes.POINTER(ctypes.c_uint64))
            names.append(ctypes.string_at(child[_SCHEMA_NAME]).decode())
        return names

    def to_arrow(self):
        """The rows as a ``pyarrow.Table``. Needs pyarrow.

        >>> import plasma as pm
        >>> pm.sql("SELECT 1 AS one").to_arrow().to_pydict()
        {'one': [1]}
        """
        if self._table is None:
            pa = _pyarrow("to_arrow()")
            batch = pa.RecordBatch._import_from_c(ctypes.addressof(self._array), ctypes.addressof(self._schema))
            self._table = pa.Table.from_batches([batch])
        return self._table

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

    def __del__(self):
        if self._table is None:
            _release(self._array, _ARRAY_RELEASE)
            _release(self._schema, _SCHEMA_RELEASE)


def sql(query: str, /, **tables) -> Result:
    """Run a SQL query on all cores and return its rows.

    Tables are found by name: first the keyword arguments, then the caller's local variables, then
    its global variables. A table is a ``pyarrow.Table`` or ``RecordBatch``, a ``pandas.DataFrame``,
    a :class:`Result`, or any object with ``__arrow_c_stream__``. A keyword argument may also be the
    path of a Parquet file (``.parquet``) or a CSV file. Unquoted names in SQL are lower case, so a
    variable with capitals needs double quotes: ``FROM "Orders"``.

    Raises :class:`SqlError` if the query is refused or fails.

    >>> import plasma as pm
    >>> import pyarrow as pa
    >>> orders = pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
    >>> pm.sql("SELECT city, sum(qty) AS total FROM orders GROUP BY city ORDER BY city").to_arrow().to_pydict()
    {'city': ['Lima', 'Oslo'], 'total': [5, 5]}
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


def _names(query: str) -> list[str]:
    names = []
    for match in _TOKENS.finditer(query):
        quoted, bare = match.group(1), match.group(2)
        name = quoted.replace('""', '"') if quoted is not None else bare
        if name and name not in names:
            names.append(name)
    return names


def _is_table(value) -> bool:
    if isinstance(value, Result):
        return True
    kind = type(value)
    if (kind.__module__, kind.__name__) in {("pyarrow.lib", "Table"), ("pyarrow.lib", "RecordBatch"), ("pandas.core.frame", "DataFrame")}:
        return True
    return not isinstance(value, type) and hasattr(value, "__arrow_c_stream__")


def _run(query: str, tables: dict) -> Result:
    files = []
    names = []
    exported = []
    try:
        for name, value in tables.items():
            if isinstance(value, (str, os.PathLike)):
                files.append({"name": name, "path": os.fspath(value)})
            elif isinstance(value, Result) and value._table is None:
                names.append(name)
                exported.append((value._schema, value._array, False))
            elif _is_table(value):
                for schema, array in _export(value):
                    names.append(name)
                    exported.append((schema, array, True))
            else:
                raise TypeError(
                    f"table `{name}` is a {type(value).__name__}; pass a pyarrow Table or RecordBatch, a pandas "
                    "DataFrame, a plasma Result, an object with __arrow_c_stream__, or a file path"
                )
        return _call(query, files, names, exported)
    finally:
        for schema, array, owned in exported:
            if owned:
                _release(array, _ARRAY_RELEASE)
                _release(schema, _SCHEMA_RELEASE)


def _call(query, files, names, exported) -> Result:
    lib = _native.library()
    request = json.dumps({"query": query, "files": files, "tables": names}).encode()
    count = len(exported)
    schemas = (ctypes.c_uint64 * count)(*[ctypes.addressof(s) for s, _, _ in exported])
    arrays = (ctypes.c_uint64 * count)(*[ctypes.addressof(a) for _, a, _ in exported])
    out_schema = (ctypes.c_uint64 * _SCHEMA_SLOTS)()
    out_array = (ctypes.c_uint64 * _ARRAY_SLOTS)()
    error = ctypes.create_string_buffer(_ERROR_BYTES)
    failed = _native.call(
        "plasma_sql",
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
        error,
        len(error),
    )
    if failed:
        raise SqlError(error.raw[:failed].decode(errors="replace"))
    return Result(out_schema, out_array)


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
