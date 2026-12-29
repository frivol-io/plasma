"""Plasma: a bloody fast dataframe and SQL engine written in Blood.

>>> import plasma
>>> plasma.__version__
'0.0.0'
"""

from plasma._sql import Result, SqlError, sql
from plasma.frame import (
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
    read_parquet,
    scan_csv,
    scan_parquet,
    sum,
)

__all__ = [
    "Expr",
    "Grouped",
    "LazyFrame",
    "Result",
    "SqlError",
    "__version__",
    "avg",
    "col",
    "count",
    "from_arrow",
    "from_pandas",
    "lit",
    "max",
    "min",
    "read_csv",
    "read_parquet",
    "scan_csv",
    "scan_parquet",
    "sql",
    "sum",
]

__version__ = "0.0.0"
