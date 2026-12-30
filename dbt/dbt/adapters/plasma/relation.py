"""The dbt relation of the Plasma adapter: a file under the data directory."""

import os
from typing import Optional

from dbt.adapters.base import BaseRelation

from dbt.adapters.plasma import _sql


class PlasmaRelation(BaseRelation):
    """A relation is one Parquet/CSV file (a table) or one ``.view.sql`` sidecar (a view).

    In generated SQL the relation renders as its quoted identifier only, because Plasma's
    ``pm.sql`` binds plain names to tables, not ``database.schema.identifier`` paths; the
    schema decides which directory the file lives in.

    >>> rel = PlasmaRelation.create(database="plasma", schema="main", identifier="orders", type="table")
    >>> rel.render()
    '"orders"'
    >>> rel.data_file("/data", "parquet")
    '/data/main/orders.parquet'
    >>> rel.view_file("/data")
    '/data/main/orders.view.sql'
    """

    def render(self) -> str:
        """The quoted identifier, the name ``pm.sql`` binds the relation's file to.

        >>> PlasmaRelation.create(schema="main", identifier="v", type="view").render()
        '"v"'
        """
        identifier = self.path.identifier
        if identifier is None:
            return ""
        if self.quote_policy.identifier:
            return _sql.quote_ident(identifier)
        return identifier

    def data_file(self, data_dir: str, fmt: str) -> str:
        """The file this relation is stored as when it is a table.

        >>> PlasmaRelation.create(schema="main", identifier="orders").data_file("/data", "csv")
        '/data/main/orders.csv'
        """
        return _sql.relation_file_path(data_dir, self.schema, self.identifier, fmt)

    def view_file(self, data_dir: str) -> str:
        """The sidecar file this relation's SQL is stored in when it is a view.

        >>> PlasmaRelation.create(schema="main", identifier="v").view_file("/data")
        '/data/main/v.view.sql'
        """
        return _sql.view_file_path(data_dir, self.schema, self.identifier)

    def existing_file(self, data_dir: str, fmt: str) -> Optional[str]:
        """The data file or view sidecar that currently backs this relation, if any.

        >>> import tempfile, os
        >>> with tempfile.TemporaryDirectory() as d:
        ...     rel = PlasmaRelation.create(schema="main", identifier="orders")
        ...     before = rel.existing_file(d, "parquet")
        ...     os.makedirs(os.path.join(d, "main"))
        ...     open(rel.data_file(d, "parquet"), "w").close()
        ...     after = rel.existing_file(d, "parquet")
        ...     (before, after == rel.data_file(d, "parquet"))
        (None, True)
        """
        for candidate in (self.data_file(data_dir, fmt), self.view_file(data_dir)):
            if os.path.isfile(candidate):
                return candidate
        return None
