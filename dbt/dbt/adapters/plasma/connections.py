"""Credentials and the connection protocol of dbt-plasma, over plasma's Python API.

One open connection is a :class:`PlasmaConnection`: the data directory from the credentials
plus the Plasma engine. Running SQL is ``pm.sql`` with the query's table names bound to the
relation files (or, for views, to the result of the view's stored SQL); writing a result
is a LazyFrame sink (``pm.write_parquet`` / ``pm.write_csv``).
"""

import os
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Dict, Iterator, Optional, Tuple

import plasma as pm
from dbt.adapters.contracts.connection import (
    AdapterResponse,
    Connection,
    ConnectionState,
    Credentials,
)
from dbt.adapters.sql import SQLConnectionManager
from dbt_common.clients.agate_helper import empty_table, table_from_data_flat
from dbt_common.exceptions import DbtRuntimeError

from dbt.adapters.plasma import _sql


@dataclass
class PlasmaCredentials(Credentials):
    """Profile credentials for the Plasma adapter.

    ``path`` is the data directory: each schema is a subdirectory of it and each relation a
    file in the schema's subdirectory (``<path>/<schema>/<identifier>.parquet`` by default).
    ``database`` is accepted (dbt requires it) but not part of the file layout. ``format`` is
    the file format written for table relations: ``parquet`` (the default) or ``csv``.

    >>> creds = PlasmaCredentials(database="plasma", schema="main", path="/tmp/data")
    >>> creds.type, creds.unique_field, creds.format
    ('plasma', '/tmp/data', 'parquet')
    >>> PlasmaCredentials(database="d", schema="s", format="json")
    Traceback (most recent call last):
    ...
    ValueError: unsupported format 'json'; use one of parquet, csv
    """

    database: str = "plasma"
    schema: str = "main"
    path: str = "plasma_data"
    format: str = "parquet"

    def __post_init__(self) -> None:
        _sql.validate_format(self.format)

    @property
    def type(self) -> str:
        """The adapter type name, as in the profile's ``type: plasma``.

        >>> PlasmaCredentials(database="d", schema="s").type
        'plasma'
        """
        return "plasma"

    @property
    def unique_field(self) -> str:
        """The data directory uniquely identifies a Plasma connection.

        >>> PlasmaCredentials(database="d", schema="s", path="/x").unique_field
        '/x'
        """
        return self.path

    def _connection_keys(self) -> Tuple[str, ...]:
        return ("database", "schema", "path", "format")


def _run_pm_sql(_query: str, _tables: Dict[str, Any]) -> pm.Result:
    # Called in its own frame so pm.sql's caller-scope table lookup sees only
    # these two locals and never a stray string local of the adapter.
    return pm.sql(_query, **_tables)


class PlasmaConnection:
    """The handle of one open connection: the credentials plus Plasma's Python API.

    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as d:
    ...     conn = PlasmaConnection(PlasmaCredentials(database="d", schema="main", path=d))
    ...     conn.open()
    ...     conn.run("SELECT 1 AS one").to_arrow().to_pylist()
    [{'one': 1}]
    """

    def __init__(self, credentials: PlasmaCredentials) -> None:
        """Wrap the ``credentials``; call :meth:`open` to make the data directory."""
        self.credentials = credentials
        self._resolving: set[str] = set()

    @property
    def data_dir(self) -> str:
        """The absolute data directory relations are stored under.

        >>> PlasmaConnection(PlasmaCredentials(database="d", schema="s", path="data")).data_dir == os.path.abspath("data")
        True
        """
        return os.path.abspath(os.fspath(self.credentials.path))

    def open(self) -> None:
        """Make the data directory if it does not exist."""
        os.makedirs(self.data_dir, exist_ok=True)

    def close(self) -> None:
        """Close the connection; Plasma results are garbage-collected, so this is a no-op."""

    def rollback(self) -> None:
        """Roll back; the adapter runs no transactions, so this is a no-op."""

    def run(self, sql: str, tables: Optional[Dict[str, Any]] = None) -> pm.Result:
        """Run one SQL query with ``pm.sql``, binding the names the query uses.

        Names in ``tables`` bind as given (a file path, a ``pm.Result``, ...); every other
        identifier in the query is resolved against the current schema's directory: a
        ``.view.sql`` sidecar to the result of its stored SQL, a data file to its path.

        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     conn = PlasmaConnection(PlasmaCredentials(database="d", schema="main", path=d))
        ...     conn.open()
        ...     os.makedirs(os.path.join(d, "main"))
        ...     pm.write_parquet({"a": [1, 2]}, os.path.join(d, "main", "t.parquet"))
        ...     conn.run('SELECT sum(a) AS total FROM "t"').to_arrow().to_pylist()
        [{'total': 3}]
        """
        resolved = self.resolve_tables(sql, tables)
        return _run_pm_sql(_sql.strip_semicolon(sql), resolved)

    def resolve_tables(self, sql: str, tables: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Map every relation name in ``sql`` to a ``pm.sql`` table source.

        Explicit ``tables`` win; the rest are looked up in the credentials' schema directory.
        """
        resolved: Dict[str, Any] = dict(tables or {})
        for name in _sql.identifiers_in_sql(sql):
            if name in resolved:
                continue
            source = self._source_for(name)
            if source is not None:
                resolved[name] = source
        return resolved

    def _source_for(self, name: str) -> Optional[Any]:
        schema = self.credentials.schema
        view = _sql.view_file_path(self.data_dir, schema, name)
        if os.path.isfile(view) and name not in self._resolving:
            self._resolving.add(name)
            try:
                with open(view) as f:
                    view_sql = f.read()
                return self.run(view_sql)
            finally:
                self._resolving.discard(name)
        formats = (self.credentials.format,) + tuple(f for f in _sql.DATA_FORMATS if f != self.credentials.format)
        for fmt in formats:
            path = _sql.relation_file_path(self.data_dir, schema, name, fmt)
            if os.path.isfile(path):
                return path
        return None

    def write_result(self, result: pm.Result, path: str) -> None:
        """Write a query result to ``path`` in the credentials' format (Parquet or CSV).

        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     conn = PlasmaConnection(PlasmaCredentials(database="d", schema="main", path=d, format="csv"))
        ...     conn.write_result(conn.run("SELECT 1 AS a"), os.path.join(d, "t.csv"))
        ...     pm.read_csv(os.path.join(d, "t.csv")).to_pylist()
        [{'a': 1}]
        """
        table = result.to_arrow().combine_chunks()
        if self.credentials.format == "csv":
            pm.write_csv(table, path)
        else:
            pm.write_parquet(table, path)


class PlasmaConnectionManager(SQLConnectionManager):
    """The connection protocol: open/close a :class:`PlasmaConnection`, execute SQL via it.

    Transactions are no-ops (Plasma runs single statements); ``execute`` runs the SQL with
    ``pm.sql`` and returns an :class:`AdapterResponse` plus, when ``fetch`` is set, an
    agate table of the rows.
    """

    TYPE = "plasma"

    @classmethod
    def open(cls, connection: Connection) -> Connection:
        """Open the connection: make the data directory and set the Plasma handle."""
        if connection.state == ConnectionState.OPEN:
            return connection
        handle = PlasmaConnection(connection.credentials)
        handle.open()
        connection.handle = handle
        connection.state = ConnectionState.OPEN
        return connection

    @classmethod
    def close(cls, connection: Connection) -> Connection:
        """Close the connection; Plasma needs no explicit teardown."""
        if connection.state in {ConnectionState.CLOSED, ConnectionState.INIT}:
            return connection
        connection.transaction_open = False
        if connection.handle is not None:
            connection.handle.close()
        connection.state = ConnectionState.CLOSED
        return connection

    def begin(self) -> None:
        """Begin a transaction (a no-op: Plasma runs single statements)."""
        self.get_thread_connection().transaction_open = True

    def commit(self) -> None:
        """Commit the transaction (a no-op: Plasma runs single statements)."""
        self.get_thread_connection().transaction_open = False

    @classmethod
    def cancel(cls, connection: Connection) -> None:
        """Cancel a query (not supported: the engine runs in-process to completion)."""

    @classmethod
    def get_response(cls, cursor: Any) -> AdapterResponse:
        """The response of a statement; :meth:`execute` builds its own from the result."""
        return AdapterResponse(_message="OK", code="SUCCESS")

    @contextmanager
    def exception_handler(self, sql: str) -> Iterator[None]:
        """Turn a Plasma error into a dbt runtime error naming the SQL.

        >>> import multiprocessing
        >>> from types import SimpleNamespace
        >>> creds = PlasmaCredentials(database="d", schema="main", path="plasma_data")
        >>> mgr = PlasmaConnectionManager(SimpleNamespace(credentials=creds), multiprocessing.get_context())
        >>> try:
        ...     with mgr.exception_handler("SELEC 1"):
        ...         raise ValueError("boom")
        ... except DbtRuntimeError as e:
        ...     print(str(e))
        Runtime Error
          Plasma refused the SQL: boom
        """
        try:
            yield
        except DbtRuntimeError:
            raise
        except Exception as exc:
            raise DbtRuntimeError(f"Plasma refused the SQL: {exc}") from exc

    def execute(
        self,
        sql: str,
        auto_begin: bool = False,
        fetch: bool = False,
        limit: Optional[int] = None,
    ) -> Tuple[AdapterResponse, Any]:
        """Run ``sql`` with ``pm.sql`` and return ``(AdapterResponse, agate table)``.

        The table is empty unless ``fetch`` is set; ``limit`` caps the fetched rows.
        """
        sql = self._add_query_comment(sql)
        connection = self.get_thread_connection()
        if auto_begin and not connection.transaction_open:
            self.begin()
        with self.exception_handler(sql):
            result = connection.handle.run(sql)
        response = AdapterResponse(
            _message=f"OK ({result.num_rows} rows)",
            code="SUCCESS",
            rows_affected=result.num_rows,
        )
        if not fetch:
            return response, empty_table()
        arrow = result.to_arrow()
        if limit is not None:
            arrow = arrow.slice(0, limit)
        return response, table_from_data_flat(arrow.to_pylist(), arrow.column_names)
