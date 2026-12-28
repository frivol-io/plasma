"""Plasma: a bloody fast dataframe and SQL engine written in Blood.

>>> import plasma
>>> plasma.__version__
'0.0.0'
"""

from plasma._sql import Result, SqlError, sql

__all__ = ["Result", "SqlError", "__version__", "sql"]

__version__ = "0.0.0"
