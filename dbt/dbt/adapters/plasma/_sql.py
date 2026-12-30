"""SQL text and file-layout helpers of the dbt-plasma adapter.

This module is deliberately free of dbt-core and plasma imports, so the SQL the
adapter generates and the file layout it maps relations to can be unit-tested
without either installed (see ``dbt/tests/test_sql_generation.py``).

Layout: a relation is one file under the data directory,
``<data_dir>/<schema>/<identifier>.<parquet|csv>``. A view is a sidecar SQL file
``<data_dir>/<schema>/<identifier>.view.sql`` holding the view's SELECT; the
connection resolves it to a query result when another query names the view.
In generated SQL a relation renders as its quoted identifier only (Plasma's
``pm.sql`` binds names to tables, not to ``schema.identifier`` paths).
"""

import os
import re

#: File formats a relation can be stored as; ``parquet`` is the default.
DATA_FORMATS = ("parquet", "csv")

#: Suffix of the sidecar file that stores a view's SQL text.
VIEW_SUFFIX = ".view.sql"

#: Names used when UNION-ing the new rows onto an existing relation.
APPEND_EXISTING = "__dbt_existing"
APPEND_NEW = "__dbt_new"

# Same token shapes as plasma's pm.sql name scanner: string literals, quoted
# identifiers, comments and bare words.
_TOKENS = re.compile(
    r"'(?:[^']|'')*'|\"((?:[^\"]|\"\")*)\"|--[^\n]*|/\*.*?\*/|([A-Za-z_][A-Za-z0-9_]*)",
    re.S,
)

_DECIMAL = re.compile(r"^decimal(?:128|256)\(\s*(\d+)\s*,\s*(\d+)\s*\)$")


def validate_format(fmt: str) -> str:
    """Return ``fmt`` if it is a supported data format, else raise.

    >>> validate_format("parquet")
    'parquet'
    >>> validate_format("csv")
    'csv'
    >>> validate_format("json")
    Traceback (most recent call last):
    ...
    ValueError: unsupported format 'json'; use one of parquet, csv
    """
    if fmt not in DATA_FORMATS:
        raise ValueError(f"unsupported format {fmt!r}; use one of {', '.join(DATA_FORMATS)}")
    return fmt


def quote_ident(name: str) -> str:
    """Quote an identifier for Plasma SQL, doubling embedded quotes.

    >>> quote_ident("my_model")
    '"my_model"'
    >>> quote_ident('weird"name')
    '"weird""name"'
    """
    return '"' + name.replace('"', '""') + '"'


def identifiers_in_sql(sql: str) -> list[str]:
    """The identifiers a query names, in order of first appearance: quoted
    names verbatim (quotes removed, doubled quotes unescaped), bare words as
    written. String literals and comments are skipped.

    >>> identifiers_in_sql('SELECT "My Model", x /* FROM y */ FROM t')
    ['SELECT', 'My Model', 'x', 'FROM', 't']
    >>> identifiers_in_sql("SELECT 'not a name' AS x FROM t")
    ['SELECT', 'AS', 'x', 'FROM', 't']
    """
    names = []
    for match in _TOKENS.finditer(sql):
        quoted, bare = match.group(1), match.group(2)
        name = quoted.replace('""', '"') if quoted is not None else bare
        if name and name not in names:
            names.append(name)
    return names


def schema_dir(data_dir: str, schema: str) -> str:
    """The directory that holds the relations of one schema.

    >>> schema_dir("/data", "main")
    '/data/main'
    """
    return os.path.join(os.fspath(data_dir), schema)


def relation_file_path(data_dir: str, schema: str, identifier: str, fmt: str) -> str:
    """The file a table relation is stored as.

    >>> relation_file_path("/data", "main", "orders", "parquet")
    '/data/main/orders.parquet'
    >>> relation_file_path("/data", "main", "orders", "csv")
    '/data/main/orders.csv'
    """
    validate_format(fmt)
    return os.path.join(schema_dir(data_dir, schema), f"{identifier}.{fmt}")


def view_file_path(data_dir: str, schema: str, identifier: str) -> str:
    """The sidecar file a view relation's SQL is stored in.

    >>> view_file_path("/data", "main", "v")
    '/data/main/v.view.sql'
    """
    return os.path.join(schema_dir(data_dir, schema), f"{identifier}{VIEW_SUFFIX}")


def strip_semicolon(sql: str) -> str:
    """Drop trailing whitespace and one trailing semicolon from compiled model SQL.

    >>> strip_semicolon("SELECT 1;  ")
    'SELECT 1'
    >>> strip_semicolon("SELECT 1")
    'SELECT 1'
    """
    stripped = sql.strip()
    if stripped.endswith(";"):
        stripped = stripped[:-1].rstrip()
    return stripped


def schema_probe_sql(quoted_relation: str) -> str:
    """A query that returns no rows but reveals a relation's columns and types.

    >>> schema_probe_sql(quote_ident("orders"))
    'SELECT * FROM "orders" LIMIT 0'
    """
    return f"SELECT * FROM {quoted_relation} LIMIT 0"


def union_all_sql(existing_quoted: str, new_quoted: str) -> str:
    """The append statement: existing rows first (they set the column order), then the new ones.

    >>> union_all_sql(quote_ident(APPEND_EXISTING), quote_ident(APPEND_NEW))
    'SELECT * FROM "__dbt_existing" UNION ALL SELECT * FROM "__dbt_new"'
    """
    return f"SELECT * FROM {existing_quoted} UNION ALL SELECT * FROM {new_quoted}"


_INT_TYPES = {
    "int8": "tinyint",
    "int16": "smallint",
    "int32": "integer",
    "int64": "bigint",
    "uint8": "utinyint",
    "uint16": "usmallint",
    "uint32": "uinteger",
    "uint64": "ubigint",
}

_TEXT_TYPES = {"string", "large_string", "string_view", "utf8", "large_utf8"}
_BINARY_TYPES = {"binary", "large_binary", "binary_view"}
_DATE_TYPES = {"date32[day]", "date64[ms]"}
_TIME_PREFIXES = ("time32[", "time64[")


def plasma_type_for_arrow(arrow_type: str) -> str:
    """The Plasma SQL type name for an Arrow type name, as in ``str(pa_type)``.

    >>> plasma_type_for_arrow("int64")
    'bigint'
    >>> plasma_type_for_arrow("string_view")
    'text'
    >>> plasma_type_for_arrow("timestamp[us, tz=UTC]")
    'timestamp'
    >>> plasma_type_for_arrow("decimal128(10, 2)")
    'decimal(10, 2)'
    >>> plasma_type_for_arrow("list<item: int64>")
    Traceback (most recent call last):
    ...
    ValueError: no Plasma SQL type for Arrow type 'list<item: int64>'
    """
    name = arrow_type.strip().lower()
    if name in _INT_TYPES:
        return _INT_TYPES[name]
    if name == "bool":
        return "boolean"
    if name == "float":
        return "real"
    if name == "double":
        return "double precision"
    if name in _TEXT_TYPES:
        return "text"
    if name in _BINARY_TYPES:
        return "bytea"
    if name in _DATE_TYPES:
        return "date"
    if name.startswith(_TIME_PREFIXES):
        return "time"
    if name.startswith("timestamp["):
        return "timestamp"
    decimal = _DECIMAL.match(name)
    if decimal:
        return f"decimal({decimal.group(1)}, {decimal.group(2)})"
    raise ValueError(f"no Plasma SQL type for Arrow type {arrow_type!r}")
