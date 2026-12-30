"""The dbt-plasma adapter: dbt-core over Plasma's Python API, local files as relations.

Importing this package does not require dbt-core (only :data:`Plugin` and the adapter
classes do): :mod:`dbt.adapters.plasma._sql`, the SQL-generation helpers, imports cleanly
without it, so ``dbt/tests/test_sql_generation.py`` runs in any environment.
"""

import os

__all__ = [
    "PlasmaAdapter",
    "PlasmaConnection",
    "PlasmaConnectionManager",
    "PlasmaCredentials",
    "PlasmaRelation",
    "Plugin",
]


def _include_path() -> str:
    return os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "include", "plasma"))


def __getattr__(name: str):
    # Lazy so that `import dbt.adapters.plasma._sql` works without dbt-core installed.
    if name == "Plugin":
        from dbt.adapters.base.plugin import AdapterPlugin

        from dbt.adapters.plasma.connections import PlasmaConnectionManager, PlasmaCredentials
        from dbt.adapters.plasma.impl import PlasmaAdapter
        from dbt.adapters.plasma.relation import PlasmaRelation

        return AdapterPlugin(
            adapter=PlasmaAdapter,
            credentials=PlasmaCredentials,
            include_path=_include_path(),
        )
    if name == "PlasmaAdapter":
        from dbt.adapters.plasma.impl import PlasmaAdapter

        return PlasmaAdapter
    if name in ("PlasmaConnection", "PlasmaConnectionManager", "PlasmaCredentials"):
        from dbt.adapters.plasma import connections

        return getattr(connections, name)
    if name == "PlasmaRelation":
        from dbt.adapters.plasma.relation import PlasmaRelation

        return PlasmaRelation
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
