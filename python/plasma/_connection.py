import ctypes
import json
import os
import re
import threading
import weakref

from plasma import _native
from plasma._delta import DeltaTable, is_delta_path
from plasma._sql import _MISSING_TABLE, Result, SqlError, _engine, _run

_QUERY = re.compile(r"\s*(select|with|values)\b", re.I)


class Connection:
    """A data directory that is open, with its tables and views. :func:`connect` makes these.

    Several threads can use one connection. Their statements run one after the other.

    >>> import plasma as pm, tempfile
    >>> with tempfile.TemporaryDirectory() as tmp, pm.connect(tmp) as con:
    ...     _ = con.sql("CREATE TABLE t AS SELECT 1 AS one")
    ...     con.sql("SELECT one FROM t").to_arrow().to_pydict()
    {'one': [1]}
    """

    def __init__(self, dir: str | os.PathLike = ".plasma", *, memory_limit: int = 0):
        """Open the data directory; see :func:`connect`.

        >>> import plasma as pm, tempfile
        >>> with tempfile.TemporaryDirectory() as tmp, pm.Connection(tmp) as con:
        ...     con.sql("SELECT 1 AS one").num_rows
        1
        """
        self._handle = 0
        self._dir = os.fspath(dir)
        self._lock = threading.RLock()
        self._results = weakref.WeakSet()
        request = json.dumps({"dir": self._dir, "memory_limit": memory_limit}).encode()
        handle = ctypes.c_uint64()
        _engine("plasma_session_open", request, len(request), ctypes.byref(handle))
        self._handle = handle.value

    def sql(self, query: str, /, **tables) -> Result:
        """Run one SQL statement and return its result.

        A query gives its rows. Any other statement gives one row with two columns: ``result`` says what it
        did, and ``rows`` is the number of rows it wrote, or null if it writes none.

        Keyword arguments are tables for this statement only: the same kinds as in :func:`sql`, except
        Delta tables. Unlike :func:`sql`, this does not look at your variables. Raises :class:`SqlError`
        if the statement is refused or fails, or if the connection is closed.

        >>> import plasma as pm, pyarrow as pa, tempfile
        >>> orders = pa.table({"city": ["Oslo", "Lima"], "qty": [2, 5]})
        >>> with tempfile.TemporaryDirectory() as tmp, pm.connect(tmp) as con:
        ...     made = con.sql("CREATE TABLE big AS SELECT * FROM o WHERE qty > 2", o=orders)
        ...     made.to_arrow().column("rows").to_pylist()
        ...     con.sql("SELECT city FROM big").to_arrow().to_pydict()
        [1]
        {'city': ['Lima']}
        """
        for name, value in tables.items():
            if isinstance(value, DeltaTable) or isinstance(value, (str, os.PathLike)) and is_delta_path(os.fspath(value)):
                raise TypeError(
                    f"table `{name}` is a Delta table, which a connection cannot read yet; pass the result of "
                    f'pm.sql("SELECT * FROM {name}", {name}=...) instead'
                )
        reads = _QUERY.match(query)
        with self._lock:
            if not self._handle:
                raise SqlError("the connection is closed; open it again with pm.connect")
            if not reads:
                # Results read the files of their tables as you take the rows, and this statement may change those.
                for result in list(self._results):
                    result._finish()
            try:
                result = _run(query, tables, self._handle, self._lock)
            except SqlError as e:
                if not reads or not _MISSING_TABLE.match(str(e)):
                    raise
                raise SqlError(f"{e}. To use a variable or a file as a table, pass it as a keyword argument") from None
            self._results.add(result)
            return result

    def close(self) -> None:
        """Close the connection. Its views are gone; its tables stay in the data directory. Results that you
        have already can still be read. Closing twice does nothing.

        >>> import plasma as pm, tempfile
        >>> with tempfile.TemporaryDirectory() as tmp:
        ...     con = pm.connect(tmp)
        ...     con.close()
        ...     try:
        ...         con.sql("SELECT 1")
        ...     except pm.SqlError as e:
        ...         print(e)
        the connection is closed; open it again with pm.connect
        """
        with self._lock:
            if self._handle:
                _native.call("plasma_session_close", self._handle)
                self._handle = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __repr__(self) -> str:
        """The data directory, and whether the connection is closed.

        >>> import plasma as pm, tempfile
        >>> with tempfile.TemporaryDirectory() as tmp:
        ...     con = pm.connect(tmp)
        ...     con.close()
        ...     repr(con).endswith("closed>")
        True
        """
        return f"<plasma.Connection: {self._dir}, {'open' if self._handle else 'closed'}>"

    def __del__(self):
        if getattr(self, "_handle", 0):
            self.close()


def connect(dir: str | os.PathLike = ".plasma", *, memory_limit: int = 0) -> Connection:
    """Open a data directory and return a :class:`Connection` that runs SQL statements on it.

    Each ``.parquet`` file in ``dir`` is a table with the name of the file, and ``CREATE TABLE AS`` adds
    such files. The directory is made if it does not exist. ``memory_limit`` is the most bytes that one
    statement may hold; 0 means 80% of the machine's memory.

    A connection sees the tables that were there when it was opened, and its own. Don't change the same
    directory from two connections at the same time.

    >>> import plasma as pm, tempfile
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     with pm.connect(tmp) as con:
    ...         _ = con.sql("CREATE TABLE t AS SELECT 1 AS one")
    ...     with pm.connect(tmp) as con:
    ...         con.sql("SELECT one FROM t").to_arrow().to_pydict()
    {'one': [1]}
    """
    return Connection(dir, memory_limit=memory_limit)
