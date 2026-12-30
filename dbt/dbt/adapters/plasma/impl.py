"""The Plasma adapter: dbt-core's relation + credentials + connection protocol over Plasma.

Relations are files under the data directory (see :mod:`dbt.adapters.plasma._sql`); the
materializations in ``dbt/include/plasma/macros`` call the ``@available`` methods below
(``create_table_as``, ``create_view_as``, ``append_to_relation``) instead of running DDL,
because Plasma's Python API runs queries with ``pm.sql`` and writes results with LazyFrame
sinks.
"""

import os
import shutil
from typing import Any, List, Optional

import plasma as pm
from dbt.adapters.base import RelationType
from dbt.adapters.base.column import Column
from dbt.adapters.base.meta import available
from dbt.adapters.contracts.connection import AdapterResponse
from dbt.adapters.sql import SQLAdapter
from dbt_common.exceptions import DbtRuntimeError

from dbt.adapters.plasma import _sql
from dbt.adapters.plasma.connections import PlasmaConnection, PlasmaConnectionManager, PlasmaCredentials
from dbt.adapters.plasma.relation import PlasmaRelation


class PlasmaAdapter(SQLAdapter):
    """dbt-core adapter for Plasma: local Parquet/CSV files as relations.

    >>> PlasmaAdapter.type()
    'plasma'
    """

    ConnectionManager = PlasmaConnectionManager
    Relation = PlasmaRelation

    @classmethod
    def date_function(cls) -> str:
        """The SQL for the current timestamp; Plasma spells it ``CURRENT_TIMESTAMP``.

        >>> PlasmaAdapter.date_function()
        'current_timestamp'
        """
        return "current_timestamp"

    @classmethod
    def convert_text_type(cls, agate_table: Any, col_idx: int) -> str:
        """Text columns are Plasma ``text``."""
        return "text"

    @classmethod
    def convert_number_type(cls, agate_table: Any, col_idx: int) -> str:
        """Numbers with a fractional part are ``double precision``, the rest ``bigint``."""
        import agate

        decimals = agate_table.aggregate(agate.MaxPrecision(col_idx))
        return "double precision" if decimals else "bigint"

    @classmethod
    def convert_integer_type(cls, agate_table: Any, col_idx: int) -> str:
        """Integers are Plasma ``bigint``."""
        return "bigint"

    @classmethod
    def convert_boolean_type(cls, agate_table: Any, col_idx: int) -> str:
        """Booleans are Plasma ``boolean``."""
        return "boolean"

    @classmethod
    def convert_datetime_type(cls, agate_table: Any, col_idx: int) -> str:
        """Datetimes are Plasma ``timestamp``."""
        return "timestamp"

    @classmethod
    def convert_date_type(cls, agate_table: Any, col_idx: int) -> str:
        """Dates are Plasma ``date``."""
        return "date"

    @classmethod
    def convert_time_type(cls, agate_table: Any, col_idx: int) -> str:
        """Times are Plasma ``time``."""
        return "time"

    def is_cancelable(self) -> bool:
        """Queries cannot be cancelled; the engine runs in-process to completion.

        >>> PlasmaAdapter.is_cancelable(object())
        False
        """
        return False

    # -- helpers ------------------------------------------------------------

    def _credentials(self) -> PlasmaCredentials:
        return self.connections.profile.credentials

    def _handle(self) -> PlasmaConnection:
        return self.connections.get_thread_connection().handle

    def _data_dir(self) -> str:
        return self._handle().data_dir

    # -- schemas are directories ---------------------------------------------

    def create_schema(self, relation: PlasmaRelation) -> None:
        """Create the schema's directory under the data directory.

        >>> import multiprocessing
        >>> from types import SimpleNamespace
        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     creds = PlasmaCredentials(database="d", schema="main", path=d)
        ...     config = SimpleNamespace(credentials=creds, log_cache_events=False)
        ...     adapter = PlasmaAdapter(config, multiprocessing.get_context())
        ...     _conn = adapter.connections.set_connection_name("t")
        ...     schema_rel = PlasmaRelation.create(database="d", schema="new_schema")
        ...     adapter.create_schema(schema_rel)
        ...     os.path.isdir(os.path.join(d, "new_schema"))
        True
        """
        os.makedirs(_sql.schema_dir(self._data_dir(), relation.schema), exist_ok=True)

    def drop_schema(self, relation: PlasmaRelation) -> None:
        """Remove the schema's directory and everything in it."""
        shutil.rmtree(_sql.schema_dir(self._data_dir(), relation.schema), ignore_errors=True)

    def list_schemas(self, database: str) -> List[str]:
        """The subdirectories of the data directory.

        >>> import multiprocessing
        >>> from types import SimpleNamespace
        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     creds = PlasmaCredentials(database="d", schema="main", path=d)
        ...     config = SimpleNamespace(credentials=creds, log_cache_events=False)
        ...     adapter = PlasmaAdapter(config, multiprocessing.get_context())
        ...     _conn = adapter.connections.set_connection_name("t")
        ...     os.makedirs(os.path.join(d, "main"))
        ...     os.makedirs(os.path.join(d, "other"))
        ...     adapter.list_schemas("d")
        ['main', 'other']
        """
        data_dir = self._data_dir()
        os.makedirs(data_dir, exist_ok=True)
        return sorted(d for d in os.listdir(data_dir) if os.path.isdir(os.path.join(data_dir, d)))

    # -- relations are files --------------------------------------------------

    def list_relations_without_caching(self, schema_relation: PlasmaRelation) -> List[PlasmaRelation]:
        """The relations in the schema's directory: data files are tables, ``.view.sql`` files are views.

        >>> import multiprocessing
        >>> from types import SimpleNamespace
        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     creds = PlasmaCredentials(database="d", schema="main", path=d)
        ...     config = SimpleNamespace(credentials=creds, log_cache_events=False)
        ...     adapter = PlasmaAdapter(config, multiprocessing.get_context())
        ...     _conn = adapter.connections.set_connection_name("t")
        ...     os.makedirs(os.path.join(d, "main"))
        ...     open(os.path.join(d, "main", "orders.parquet"), "w").close()
        ...     open(os.path.join(d, "main", "v.view.sql"), "w").close()
        ...     sorted((r.identifier, str(r.type)) for r in adapter.list_relations_without_caching(PlasmaRelation.create(database="d", schema="main")))
        [('orders', 'table'), ('v', 'view')]
        """
        schema_dir = _sql.schema_dir(self._data_dir(), schema_relation.schema)
        relations: List[PlasmaRelation] = []
        if not os.path.isdir(schema_dir):
            return relations
        for entry in sorted(os.listdir(schema_dir)):
            path = os.path.join(schema_dir, entry)
            if not os.path.isfile(path):
                continue
            if entry.endswith(_sql.VIEW_SUFFIX):
                identifier = entry[: -len(_sql.VIEW_SUFFIX)]
                type_ = RelationType.View
            elif entry.endswith(".parquet") or entry.endswith(".csv"):
                identifier = entry.rsplit(".", 1)[0]
                type_ = RelationType.Table
            else:
                continue
            relations.append(
                PlasmaRelation.create(
                    database=schema_relation.database,
                    schema=schema_relation.schema,
                    identifier=identifier,
                    type=type_,
                )
            )
        return relations

    def get_columns_in_relation(self, relation: PlasmaRelation) -> List[Column]:
        """The columns of the relation, from a ``LIMIT 0`` probe of its file or view SQL.

        >>> import multiprocessing
        >>> from types import SimpleNamespace
        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     creds = PlasmaCredentials(database="d", schema="main", path=d)
        ...     config = SimpleNamespace(credentials=creds, log_cache_events=False)
        ...     adapter = PlasmaAdapter(config, multiprocessing.get_context())
        ...     _conn = adapter.connections.set_connection_name("t")
        ...     rel = PlasmaRelation.create(database="d", schema="main", identifier="t", type="table")
        ...     _ = adapter.create_table_as(rel, "SELECT 1 AS id, 'x' AS name")
        ...     [(c.column, c.dtype) for c in adapter.get_columns_in_relation(rel)]
        [('id', 'integer'), ('name', 'text')]
        """
        result = self._handle().run(_sql.schema_probe_sql(relation.render()))
        return [
            Column(field.name, _sql.plasma_type_for_arrow(str(field.type)))
            for field in result.to_arrow().schema
        ]

    def drop_relation(self, relation: PlasmaRelation) -> None:
        """Delete the relation's file (data file or view sidecar).

        >>> import multiprocessing
        >>> from types import SimpleNamespace
        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     creds = PlasmaCredentials(database="d", schema="main", path=d)
        ...     config = SimpleNamespace(credentials=creds, log_cache_events=False)
        ...     adapter = PlasmaAdapter(config, multiprocessing.get_context())
        ...     _conn = adapter.connections.set_connection_name("t")
        ...     rel = PlasmaRelation.create(database="d", schema="main", identifier="t", type="table")
        ...     _ = adapter.create_table_as(rel, "SELECT 1 AS a")
        ...     adapter.drop_relation(rel)
        ...     rel.existing_file(d, "parquet") is None
        True
        """
        if relation.type is None:
            raise DbtRuntimeError(f"Cannot drop relation {relation.render()}: its type is unknown")
        for fmt in _sql.DATA_FORMATS:
            path = relation.data_file(self._data_dir(), fmt)
            if os.path.isfile(path):
                os.unlink(path)
        view = relation.view_file(self._data_dir())
        if os.path.isfile(view):
            os.unlink(view)
        self.cache_dropped(relation)

    def rename_relation(self, from_relation: PlasmaRelation, to_relation: PlasmaRelation) -> None:
        """Move the relation's file to the new name.

        >>> import multiprocessing
        >>> from types import SimpleNamespace
        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     creds = PlasmaCredentials(database="d", schema="main", path=d)
        ...     config = SimpleNamespace(credentials=creds, log_cache_events=False)
        ...     adapter = PlasmaAdapter(config, multiprocessing.get_context())
        ...     _conn = adapter.connections.set_connection_name("t")
        ...     old = PlasmaRelation.create(database="d", schema="main", identifier="old", type="table")
        ...     new = PlasmaRelation.create(database="d", schema="main", identifier="new", type="table")
        ...     _ = adapter.create_table_as(old, "SELECT 1 AS a")
        ...     adapter.rename_relation(old, new)
        ...     new.existing_file(d, "parquet") == new.data_file(d, "parquet"), old.existing_file(d, "parquet") is None
        (True, True)
        """
        fmt = self._credentials().format
        src = from_relation.existing_file(self._data_dir(), fmt)
        if src is None:
            raise DbtRuntimeError(f"Cannot rename {from_relation.render()}: no such relation")
        dst = to_relation.data_file(self._data_dir(), fmt) if to_relation.type == RelationType.Table else to_relation.view_file(self._data_dir())
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.rename(src, dst)
        self.cache_renamed(from_relation, to_relation)

    def truncate_relation(self, relation: PlasmaRelation) -> None:
        """Rewrite the relation's file with zero rows but the same columns.

        >>> import multiprocessing
        >>> from types import SimpleNamespace
        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     creds = PlasmaCredentials(database="d", schema="main", path=d)
        ...     config = SimpleNamespace(credentials=creds, log_cache_events=False)
        ...     adapter = PlasmaAdapter(config, multiprocessing.get_context())
        ...     _conn = adapter.connections.set_connection_name("t")
        ...     rel = PlasmaRelation.create(database="d", schema="main", identifier="t", type="table")
        ...     _ = adapter.create_table_as(rel, "SELECT 1 AS a, 'x' AS b")
        ...     adapter.truncate_relation(rel)
        ...     adapter.execute('SELECT count(*) AS n FROM "t"', fetch=True)[1].rows[0][0], adapter.get_columns_in_relation(rel)[0].column
        (0, 'a')
        """
        fmt = self._credentials().format
        path = relation.data_file(self._data_dir(), fmt)
        if not os.path.isfile(path):
            raise DbtRuntimeError(f"Cannot truncate {relation.render()}: no such relation")
        empty = pm.scan_parquet(path) if fmt == "parquet" else pm.scan_csv(path)
        frame = empty.limit(0).collect()
        os.unlink(path)
        if fmt == "csv":
            frame.write_csv(path)
        else:
            frame.write_parquet(path)

    # -- materialization entry points, called from the Jinja macros ----------

    @available
    def create_table_as(self, relation: PlasmaRelation, sql: str, temporary: bool = False) -> AdapterResponse:
        """Materialize ``sql`` as a table: run it, write the rows to the relation's file.

        Called by the ``table`` materialization macro, which stores the returned response
        as the model's ``main`` result. Temporary relations are not
        supported (Plasma has no session-local tables).

        >>> import multiprocessing
        >>> from types import SimpleNamespace
        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     creds = PlasmaCredentials(database="d", schema="main", path=d)
        ...     config = SimpleNamespace(credentials=creds, log_cache_events=False)
        ...     adapter = PlasmaAdapter(config, multiprocessing.get_context())
        ...     _conn = adapter.connections.set_connection_name("t")
        ...     rel = PlasmaRelation.create(database="d", schema="main", identifier="orders", type="table")
        ...     _ = adapter.create_table_as(rel, "SELECT 1 AS id, 'x' AS city")
        ...     os.path.isfile(os.path.join(d, "main", "orders.parquet"))
        ...     tuple(adapter.execute('SELECT * FROM "orders"', fetch=True)[1].rows[0])
        True
        (1, 'x')
        """
        if temporary:
            raise DbtRuntimeError("The plasma adapter does not support temporary relations")
        creds = self._credentials()
        handle = self._handle()
        path = relation.data_file(handle.data_dir, creds.format)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        result = handle.run(sql)
        handle.write_result(result, path)
        self.cache_added(relation.incorporate(type=RelationType.Table))
        return AdapterResponse(
            _message=f"OK ({result.num_rows} rows written to {path})",
            code="SUCCESS",
            rows_affected=result.num_rows,
        )

    @available
    def create_view_as(self, relation: PlasmaRelation, sql: str) -> AdapterResponse:
        """Materialize ``sql`` as a view: store the SQL in the relation's ``.view.sql`` sidecar.

        Called by the ``view`` materialization macro. The stored SQL is run (and bound as a
        table) whenever another query references the view by name.

        >>> import multiprocessing
        >>> from types import SimpleNamespace
        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     creds = PlasmaCredentials(database="d", schema="main", path=d)
        ...     config = SimpleNamespace(credentials=creds, log_cache_events=False)
        ...     adapter = PlasmaAdapter(config, multiprocessing.get_context())
        ...     _conn = adapter.connections.set_connection_name("t")
        ...     _ = adapter.create_table_as(PlasmaRelation.create(database="d", schema="main", identifier="t", type="table"), "SELECT 2 AS a")
        ...     view = PlasmaRelation.create(database="d", schema="main", identifier="v", type="view")
        ...     _ = adapter.create_view_as(view, 'SELECT a * 10 AS a10 FROM "t"')
        ...     tuple(adapter.execute('SELECT * FROM "v"', fetch=True)[1].rows[0])
        (20,)
        """
        handle = self._handle()
        path = relation.view_file(handle.data_dir)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(_sql.strip_semicolon(sql))
        self.cache_added(relation.incorporate(type=RelationType.View))
        return AdapterResponse(_message=f"OK (view stored at {path})", code="SUCCESS")

    @available
    def append_to_relation(self, relation: PlasmaRelation, sql: str) -> AdapterResponse:
        """Append the rows of ``sql`` to the relation (the ``append`` incremental strategy).

        Called by the ``incremental`` materialization macro. Existing rows come first in a
        ``UNION ALL`` (they set the column order), then the new rows; the combined result
        rewrites the relation's file.

        >>> import multiprocessing
        >>> from types import SimpleNamespace
        >>> import tempfile
        >>> with tempfile.TemporaryDirectory() as d:
        ...     creds = PlasmaCredentials(database="d", schema="main", path=d)
        ...     config = SimpleNamespace(credentials=creds, log_cache_events=False)
        ...     adapter = PlasmaAdapter(config, multiprocessing.get_context())
        ...     _conn = adapter.connections.set_connection_name("t")
        ...     rel = PlasmaRelation.create(database="d", schema="main", identifier="events", type="table")
        ...     _ = adapter.create_table_as(rel, "SELECT 1 AS id")
        ...     _ = adapter.append_to_relation(rel, "SELECT 2 AS id")
        ...     [tuple(r) for r in adapter.execute('SELECT id FROM "events" ORDER BY id', fetch=True)[1].rows]
        [(1,), (2,)]
        """
        creds = self._credentials()
        handle = self._handle()
        path = relation.data_file(handle.data_dir, creds.format)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        new_result = handle.run(sql)
        if os.path.isfile(path):
            combined = handle.run(
                _sql.union_all_sql(_sql.quote_ident(_sql.APPEND_EXISTING), _sql.quote_ident(_sql.APPEND_NEW)),
                {_sql.APPEND_EXISTING: path, _sql.APPEND_NEW: new_result},
            )
            handle.write_result(combined, path)
        else:
            handle.write_result(new_result, path)
        self.cache_added(relation.incorporate(type=RelationType.Table))
        return AdapterResponse(
            _message=f"OK ({new_result.num_rows} rows appended to {path})",
            code="SUCCESS",
            rows_affected=new_result.num_rows,
        )
