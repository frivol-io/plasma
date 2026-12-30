"""The Plasma MCP server: read-only SQL tools over stdio, started with `plasma mcp`.

The server itself lives in :mod:`plasma.mcp.server` and needs the `mcp` extra
(``pip install 'blood-plasma[mcp]'``); the session and the read-only rules import without it.

>>> from plasma.mcp import Session
>>> Session().sources
[]
"""

from plasma.mcp.safety import Limits, Refused, check_path, check_read_only, jsonable, render_table
from plasma.mcp.session import QueryResult, Session, Source

__all__ = [
    "Limits",
    "QueryResult",
    "Refused",
    "Session",
    "Source",
    "check_path",
    "check_read_only",
    "jsonable",
    "render_table",
]
