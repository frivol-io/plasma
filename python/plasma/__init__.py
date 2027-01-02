"""Plasma: a bloody fast dataframe and SQL engine written in Blood.

>>> import plasma
>>> plasma.__version__
'0.0.0'
"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _distribution_version

from plasma._connection import Connection, connect
from plasma._delta import DeltaTable
from plasma._plan import Plan
from plasma._progress import progress
from plasma._sql import Result, SqlError, run_script, sql
from plasma.frame import (
    DataFrame,
    Expr,
    Grouped,
    LazyFrame,
    avg,
    col,
    count,
    from_arrow,
    from_pandas,
    lit,
    max,
    min,
    read_csv,
    read_delta,
    read_parquet,
    scan_csv,
    scan_delta,
    scan_parquet,
    sum,
    write_csv,
    write_parquet,
)

__all__ = [
    "Connection",
    "DataFrame",
    "DeltaTable",
    "Expr",
    "Grouped",
    "LazyFrame",
    "Plan",
    "Result",
    "SqlError",
    "__version__",
    "avg",
    "col",
    "connect",
    "count",
    "from_arrow",
    "from_pandas",
    "lit",
    "max",
    "min",
    "progress",
    "read_csv",
    "read_delta",
    "read_parquet",
    "scan_csv",
    "scan_delta",
    "scan_parquet",
    "sql",
    "sum",
    "write_csv",
    "write_parquet",
]

try:
    __version__ = _distribution_version("blood-plasma")
except PackageNotFoundError:
    __version__ = "0.0.0"
