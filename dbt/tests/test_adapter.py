"""Tests for the dbt-plasma adapter classes and the connection protocol over Plasma.

dbt-core is a dev/CI dependency only, so this module skips when it is not installed:

    uv run --no-sync --with "dbt-core>=1.10,<2" pytest dbt/tests -q

The tests use the real Plasma engine (blood-plasma, installed in this repo's venv) against
a temporary data directory, so no dbt project is needed.
"""

import multiprocessing
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip(
    "dbt.adapters.base",
    reason="dbt-core is a dev/CI dependency: uv run --no-sync --with 'dbt-core>=1.10,<2' pytest dbt/tests",
)

from dbt.adapters.base import RelationType
from dbt.adapters.contracts.connection import ConnectionState
from dbt.adapters.plasma import (
    Plugin,
    PlasmaAdapter,
    PlasmaConnection,
    PlasmaConnectionManager,
    PlasmaCredentials,
    PlasmaRelation,
)
from dbt_common.exceptions import DbtRuntimeError


def make_adapter(tmp_path, **cred_kwargs):
    """A PlasmaAdapter whose data directory is ``tmp_path``, with an open connection."""
    creds = PlasmaCredentials(database="plasma", schema="main", path=str(tmp_path), **cred_kwargs)
    config = SimpleNamespace(credentials=creds, log_cache_events=False, project_name="test_project")
    adapter = PlasmaAdapter(config, multiprocessing.get_context())
    adapter.connections.set_connection_name("test")
    return adapter


def rel(identifier, type_="table", schema="main"):
    return PlasmaRelation.create(
        database="plasma", schema=schema, identifier=identifier, type=RelationType(type_)
    )


def rows(adapter, sql):
    _, table = adapter.execute(sql, fetch=True)
    return [tuple(r) for r in table.rows]


# -- credentials ------------------------------------------------------------


def test_credentials_defaults_and_type():
    creds = PlasmaCredentials(database="d", schema="s")
    assert creds.type == "plasma"
    assert creds.format == "parquet"
    assert creds.path == "plasma_data"
    assert creds.unique_field == "plasma_data"
    assert creds._connection_keys() == ("database", "schema", "path", "format")


def test_credentials_rejects_unknown_format():
    with pytest.raises(ValueError, match="unsupported format 'json'"):
        PlasmaCredentials(database="d", schema="s", format="json")


# -- relation ---------------------------------------------------------------


def test_relation_renders_as_quoted_identifier_and_maps_to_files():
    r = rel("orders")
    assert r.render() == '"orders"'
    assert r.data_file("/data", "parquet") == os.path.join("/data", "main", "orders.parquet")
    assert r.data_file("/data", "csv") == os.path.join("/data", "main", "orders.csv")
    assert r.view_file("/data") == os.path.join("/data", "main", "orders.view.sql")


def test_relation_without_identifier_renders_empty():
    assert PlasmaRelation.create(database="d", schema="main").render() == ""


# -- plugin -----------------------------------------------------------------


def test_plugin_wires_adapter_credentials_and_include_path():
    assert Plugin.adapter is PlasmaAdapter
    assert Plugin.credentials is PlasmaCredentials
    include = Path(Plugin.include_path)
    assert (include / "dbt_project.yml").is_file()
    for name in ("table", "view", "incremental"):
        text = (include / "macros" / "materializations" / f"{name}.sql").read_text()
        assert f"{{% materialization {name}, adapter='plasma' %}}" in text


def test_include_project_name_matches_plugin_project_name():
    # dbt parses the include project's macros under the package named in its dbt_project.yml,
    # and looks materializations up in the plugin's project_name package; if they differ,
    # the adapter's materializations are "imported" and lose to the dbt defaults.
    include = Path(Plugin.include_path)
    project_yml = (include / "dbt_project.yml").read_text()
    assert f"name: {Plugin.project_name}" in project_yml


def test_adapter_type_and_date_function():
    assert PlasmaAdapter.type() == "plasma"
    assert PlasmaAdapter.date_function() == "current_timestamp"
    assert PlasmaAdapter.convert_text_type(None, 0) == "text"
    assert PlasmaAdapter.convert_integer_type(None, 0) == "bigint"
    assert PlasmaAdapter.convert_boolean_type(None, 0) == "boolean"
    assert PlasmaAdapter.convert_date_type(None, 0) == "date"
    assert PlasmaAdapter.convert_datetime_type(None, 0) == "timestamp"
    assert PlasmaAdapter.convert_time_type(None, 0) == "time"


# -- connection protocol over plasma ----------------------------------------


def test_connection_manager_open_execute_close(tmp_path):
    creds = PlasmaCredentials(database="plasma", schema="main", path=str(tmp_path))
    manager = PlasmaConnectionManager(SimpleNamespace(credentials=creds), multiprocessing.get_context())
    manager.set_connection_name("main")
    response, table = manager.execute("SELECT 1 AS one, 'x' AS letter", fetch=True)
    assert response.code == "SUCCESS"
    assert response.rows_affected == 1
    assert table.column_names == ("one", "letter")
    assert [tuple(r) for r in table.rows] == [(1, "x")]
    assert manager.get_thread_connection().state == ConnectionState.OPEN
    manager.close(manager.get_thread_connection())
    assert manager.get_thread_connection().state == ConnectionState.CLOSED


def test_connection_manager_fetch_limit_and_errors(tmp_path):
    creds = PlasmaCredentials(database="plasma", schema="main", path=str(tmp_path))
    manager = PlasmaConnectionManager(SimpleNamespace(credentials=creds), multiprocessing.get_context())
    manager.set_connection_name("main")
    _, table = manager.execute("SELECT 1 AS n UNION ALL SELECT 2 UNION ALL SELECT 3", fetch=True, limit=2)
    assert [tuple(r) for r in table.rows] == [(1,), (2,)]
    _, empty = manager.execute("SELECT 1 AS one", fetch=False)
    assert len(empty.rows) == 0
    with pytest.raises(DbtRuntimeError, match="Plasma refused the SQL"):
        manager.execute("SELEC 1")


# -- adapter over a real data directory --------------------------------------


def test_table_materialization_roundtrip(tmp_path):
    adapter = make_adapter(tmp_path)
    orders = rel("orders")
    adapter.create_table_as(orders, "SELECT 1 AS id, 'Oslo' AS city")
    assert os.path.isfile(os.path.join(str(tmp_path), "main", "orders.parquet"))
    assert rows(adapter, 'SELECT * FROM "orders"') == [(1, "Oslo")]

    cols = adapter.get_columns_in_relation(orders)
    assert [(c.column, c.dtype) for c in cols] == [("id", "integer"), ("city", "text")]

    listed = adapter.list_relations_without_caching(PlasmaRelation.create(database="plasma", schema="main"))
    assert [(r.identifier, r.type) for r in listed] == [("orders", RelationType.Table)]


def test_csv_format_roundtrip(tmp_path):
    adapter = make_adapter(tmp_path, format="csv")
    orders = rel("orders")
    adapter.create_table_as(orders, "SELECT 1 AS id, 'x' AS b")
    assert os.path.isfile(os.path.join(str(tmp_path), "main", "orders.csv"))
    assert rows(adapter, 'SELECT * FROM "orders"') == [(1, "x")]
    assert [c.column for c in adapter.get_columns_in_relation(orders)] == ["id", "b"]


def test_incremental_append(tmp_path):
    adapter = make_adapter(tmp_path)
    events = rel("events")
    adapter.create_table_as(events, "SELECT 1 AS id")
    adapter.append_to_relation(events, "SELECT 2 AS id")
    adapter.append_to_relation(events, "SELECT 3 AS id")
    assert rows(adapter, 'SELECT id FROM "events" ORDER BY id') == [(1,), (2,), (3,)]


def test_view_materialization_and_reference(tmp_path):
    adapter = make_adapter(tmp_path)
    adapter.create_table_as(rel("t"), "SELECT 2 AS a")
    view = rel("v", "view")
    adapter.create_view_as(view, 'SELECT a * 10 AS a10 FROM "t"')
    assert os.path.isfile(os.path.join(str(tmp_path), "main", "v.view.sql"))
    assert rows(adapter, 'SELECT * FROM "v"') == [(20,)]
    # a query can combine the view with a table
    assert rows(adapter, 'SELECT v.a10 + t.a AS s FROM "v", "t"') == [(22,)]
    listed = adapter.list_relations_without_caching(PlasmaRelation.create(database="plasma", schema="main"))
    assert sorted((r.identifier, r.type) for r in listed) == [("t", RelationType.Table), ("v", RelationType.View)]


def test_drop_rename_truncate(tmp_path):
    adapter = make_adapter(tmp_path)
    old = rel("old")
    adapter.create_table_as(old, "SELECT 1 AS a, 'x' AS b")
    new = rel("new")
    adapter.rename_relation(old, new)
    assert new.existing_file(str(tmp_path), "parquet") == new.data_file(str(tmp_path), "parquet")
    assert old.existing_file(str(tmp_path), "parquet") is None
    assert rows(adapter, 'SELECT * FROM "new"') == [(1, "x")]

    adapter.truncate_relation(new)
    assert rows(adapter, 'SELECT count(*) AS n FROM "new"') == [(0,)]
    assert [c.column for c in adapter.get_columns_in_relation(new)] == ["a", "b"]

    adapter.drop_relation(new)
    assert new.existing_file(str(tmp_path), "parquet") is None
    assert adapter.list_relations_without_caching(PlasmaRelation.create(database="plasma", schema="main")) == []


def test_schemas_are_directories(tmp_path):
    adapter = make_adapter(tmp_path)
    assert adapter.list_schemas("plasma") == []
    adapter.create_schema(PlasmaRelation.create(database="plasma", schema="analytics"))
    adapter.create_schema(PlasmaRelation.create(database="plasma", schema="main"))
    assert adapter.list_schemas("plasma") == ["analytics", "main"]
    adapter.drop_schema(PlasmaRelation.create(database="plasma", schema="analytics"))
    assert adapter.list_schemas("plasma") == ["main"]


def test_ref_to_missing_relation_fails_with_plasma_error(tmp_path):
    adapter = make_adapter(tmp_path)
    with pytest.raises(DbtRuntimeError, match="does not exist"):
        adapter.execute('SELECT * FROM "nope"', fetch=True)


def test_connection_resolves_tables_and_views(tmp_path):
    adapter = make_adapter(tmp_path)
    handle = adapter.connections.get_thread_connection().handle
    assert isinstance(handle, PlasmaConnection)
    adapter.create_table_as(rel("t"), "SELECT 1 AS a")
    adapter.create_view_as(rel("v", "view"), 'SELECT a + 1 AS b FROM "t"')
    resolved = handle.resolve_tables('SELECT * FROM "v", "t"')
    # the view resolves to a pm.Result, the table to its file path
    import plasma as pm

    assert isinstance(resolved["v"], pm.Result)
    assert resolved["t"] == os.path.join(str(tmp_path), "main", "t.parquet")
