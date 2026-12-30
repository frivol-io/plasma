"""Unit tests for the adapter's SQL generation and file layout.

These need neither dbt-core nor plasma: `dbt.adapters.plasma._sql` imports only the
standard library, so they also run where dbt-core is not installed.
"""

import os

import pytest

from dbt.adapters.plasma import _sql


def test_quote_ident_quotes_and_doubles():
    assert _sql.quote_ident("orders") == '"orders"'
    assert _sql.quote_ident('weird"name') == '"weird""name"'
    assert _sql.quote_ident("") == '""'


def test_identifiers_in_sql_skips_strings_and_comments():
    sql = 'SELECT "My Model", x /* FROM hidden */ FROM t -- WHERE y\nWHERE z = \'w\''
    names = _sql.identifiers_in_sql(sql)
    assert names == ["SELECT", "My Model", "x", "FROM", "t", "WHERE", "z"]


def test_identifiers_in_sql_unquotes_doubled_quotes():
    assert _sql.identifiers_in_sql('FROM "weird""name"') == ['FROM', 'weird"name']


def test_identifiers_are_deduplicated_in_order():
    assert _sql.identifiers_in_sql("SELECT a, b, a FROM t, b") == ["SELECT", "a", "b", "FROM", "t"]


def test_validate_format():
    assert _sql.validate_format("parquet") == "parquet"
    assert _sql.validate_format("csv") == "csv"
    with pytest.raises(ValueError, match="unsupported format 'json'"):
        _sql.validate_format("json")


def test_relation_file_path():
    assert _sql.relation_file_path("/data", "main", "orders", "parquet") == os.path.join("/data", "main", "orders.parquet")
    assert _sql.relation_file_path("/data", "main", "orders", "csv") == os.path.join("/data", "main", "orders.csv")
    with pytest.raises(ValueError, match="unsupported format"):
        _sql.relation_file_path("/data", "main", "orders", "json")


def test_view_file_path():
    assert _sql.view_file_path("/data", "main", "v") == os.path.join("/data", "main", "v.view.sql")


def test_schema_dir():
    assert _sql.schema_dir("/data", "main") == os.path.join("/data", "main")


def test_strip_semicolon():
    assert _sql.strip_semicolon("SELECT 1;  \n") == "SELECT 1"
    assert _sql.strip_semicolon("SELECT 1") == "SELECT 1"
    assert _sql.strip_semicolon("SELECT 1;;") == "SELECT 1;"


def test_schema_probe_sql():
    assert _sql.schema_probe_sql(_sql.quote_ident("orders")) == 'SELECT * FROM "orders" LIMIT 0'


def test_union_all_sql_existing_first():
    sql = _sql.union_all_sql(_sql.quote_ident(_sql.APPEND_EXISTING), _sql.quote_ident(_sql.APPEND_NEW))
    assert sql == 'SELECT * FROM "__dbt_existing" UNION ALL SELECT * FROM "__dbt_new"'


@pytest.mark.parametrize(
    "arrow,plasma",
    [
        ("int8", "tinyint"),
        ("int16", "smallint"),
        ("int32", "integer"),
        ("int64", "bigint"),
        ("uint8", "utinyint"),
        ("uint16", "usmallint"),
        ("uint32", "uinteger"),
        ("uint64", "ubigint"),
        ("bool", "boolean"),
        ("float", "real"),
        ("double", "double precision"),
        ("string", "text"),
        ("large_string", "text"),
        ("string_view", "text"),
        ("binary", "bytea"),
        ("date32[day]", "date"),
        ("date64[ms]", "date"),
        ("time32[s]", "time"),
        ("time64[us]", "time"),
        ("timestamp[us]", "timestamp"),
        ("timestamp[ns, tz=UTC]", "timestamp"),
        ("decimal128(10, 2)", "decimal(10, 2)"),
        ("decimal256(38, 0)", "decimal(38, 0)"),
    ],
)
def test_plasma_type_for_arrow(arrow, plasma):
    assert _sql.plasma_type_for_arrow(arrow) == plasma


def test_plasma_type_for_arrow_is_case_insensitive():
    assert _sql.plasma_type_for_arrow("Int64") == "bigint"
    assert _sql.plasma_type_for_arrow("TIMESTAMP[us]") == "timestamp"


def test_plasma_type_for_arrow_rejects_unknown():
    with pytest.raises(ValueError, match="no Plasma SQL type for Arrow type 'list<item: int64>'"):
        _sql.plasma_type_for_arrow("list<item: int64>")
