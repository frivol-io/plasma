"""Quirks for running the official ADBC validation suite against libplasma_adbc.

The suite (adbc-drivers/validation, pinned in the justfile) drives the driver through
adbc_driver_manager; this module tells it what Plasma supports and how to talk to it.
The driver library path and the data directory come from the environment
(PLASMA_ADBC_DRIVER / PLASMA_ADBC_URI), set by scripts/adbc_validation_suite.py.
"""

import os
import pathlib

from adbc_drivers_validation import model, quirks


class PlasmaQuirks(model.DriverQuirks):
    name = "plasma"
    driver = "plasma_adbc"
    driver_name = "plasma"
    vendor_name = "Plasma"
    vendor_version = "0.0.0"
    short_version = "0.0.0"
    features = model.DriverFeatures(
        connection_get_table_schema=True,
        connection_get_statistics=True,
        connection_set_current_catalog=False,
        connection_set_current_schema=False,
        connection_transactions=False,
        current_catalog="plasma",
        current_schema="public",
        get_objects=True,
        get_objects_tabletypes_filter=True,
        metadata_type_name=False,
        statement_bind=True,
        statement_bind_test_mode="insert",
        statement_bulk_ingest=True,
        statement_bulk_ingest_catalog=False,
        statement_bulk_ingest_schema=False,
        statement_bulk_ingest_temporary=False,
        statement_execute_schema=False,
        statement_get_parameter_schema=True,
        statement_prepare=True,
        statement_rows_affected=True,
        statement_rows_affected_ddl=True,
        supported_info_fields={
            0: "Plasma",
            1: "0.0.0",
            100: "plasma",
            101: "0.0.0",
            103: "1.1.0",
        },
        supported_xdbc_fields=[],
    )
    setup = model.DriverSetup(
        database={"uri": model.FromEnv("PLASMA_ADBC_URI")},
        connection={},
        statement={},
    )

    @property
    def queries_paths(self) -> tuple[pathlib.Path, ...]:
        # Driver-specific overrides of the suite's queries, merged over the base set.
        return (pathlib.Path(__file__).parent / "queries",)

    def bind_parameter(self, index: int) -> str:
        return f"${index}"

    def query_override(self, context: str, default: str) -> str:
        if context == "TestStatement.sample_table":
            # Plasma has no CREATE TABLE with a column list; a table is made by CTAS.
            return (
                'CREATE TABLE "sample_table" AS SELECT CAST(NULL AS INT) AS id, '
                "CAST(NULL AS VARCHAR) AS value WHERE 1 = 0"
            )
        return default

    def is_table_not_found(self, table_name: str | None, error: Exception) -> bool:
        status = getattr(error, "status_code", None)
        if status is not None and int(status) == 3:  # AdbcStatusCode.NOT_FOUND
            return True
        text = str(error).lower()
        if table_name is None and "drop table is not supported" in text:
            # The suite tolerates a missing DROP IF EXISTS; Plasma has no DROP TABLE at
            # all (a table of the uri directory is its .parquet file), which is the same
            # "cannot drop" answer for these cleanup statements.
            return True
        return "does not exist" in text or "not found" in text

    def split_statement(self, statement: str) -> list[str]:
        # One statement at a time; split on lines that end a statement.
        return quirks.split_statement(statement)

    def try_drop_table(
        self,
        cursor,
        *,
        table_name: str,
        schema_name: str | None = None,
        catalog_name: str | None = None,
        temporary: bool = False,
    ) -> None:
        # Plasma has no DROP TABLE: a table of the uri directory is its .parquet file.
        uri = os.environ.get("PLASMA_ADBC_URI")
        if uri:
            (pathlib.Path(uri) / f"{table_name}.parquet").unlink(missing_ok=True)


def get_quirks(param: str) -> PlasmaQuirks:
    name, _, version = param.partition(":")
    quirks_ = PlasmaQuirks()
    if name != quirks_.name or version not in {quirks_.short_version, quirks_.vendor_version}:
        raise ValueError(f"Unsupported Plasma validation parameter: {param!r}")
    return quirks_
