"""The tables of one MCP server, and the read-only queries over them through the plasma C API."""

import re
import time
from dataclasses import dataclass

from plasma import _sql
from plasma._delta import is_delta_path
from plasma.mcp.safety import Limits, Refused, check_path, check_read_only, jsonable, render_table

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class Source:
    """One registered table: its name in SQL, the file it reads, and how the file is read.

    >>> Source("orders", "/data/orders.parquet", "parquet")
    Source(name='orders', path='/data/orders.parquet', kind='parquet')
    """

    name: str
    path: str
    kind: str


@dataclass(frozen=True)
class QueryResult:
    """What one allowed query returned: the rows that fit the limits, and the table as text.

    >>> QueryResult(columns=["a"], rows=[[1]], num_rows=1, bytes=8, truncated=False, truncated_at=None, table="a\\n-\\n1")
    QueryResult(columns=['a'], rows=[[1]], num_rows=1, bytes=8, truncated=False, truncated_at=None, table='a\\n-\\n1')
    """

    columns: list[str]
    rows: list[list]
    num_rows: int
    bytes: int
    truncated: bool
    truncated_at: str | None
    table: str


class Session:
    """The sources registered at startup and the read-only queries over them.

    A source is a Parquet file, a CSV file or a Delta Lake folder, and must be inside an allowed root.
    A query runs through the C API (`plasma_sql_open`) with the sources as its tables, and only after
    :func:`~plasma.mcp.safety.check_read_only` allowed it; the rows are drained one batch at a time
    until a limit is hit.

    >>> import pathlib, tempfile
    >>> import pyarrow as pa, pyarrow.parquet as pq
    >>> with tempfile.TemporaryDirectory() as d:
    ...     p = pathlib.Path(d) / "t.parquet"
    ...     pq.write_table(pa.table({"a": [1, 2, 3]}), p)
    ...     s = Session(allow=[d])
    ...     s.add_source("t", str(p)).kind
    ...     r = s.query("SELECT sum(a) AS total FROM t")
    ...     (r.num_rows, r.columns, r.rows)
    'parquet'
    (1, ['total'], [[6]])
    """

    def __init__(self, allow=(), limits: Limits | None = None):
        """Make a session whose sources must be inside ``allow`` (default: the working directory).

        >>> Session().limits
        Limits(max_rows=1000, max_bytes=1048576, max_seconds=60.0)
        """
        self.allow = list(allow)
        self.limits = limits or Limits()
        self._sources: dict[str, Source] = {}

    @property
    def sources(self) -> list[Source]:
        """The registered sources, in the order they were added.

        >>> Session().sources
        []
        """
        return list(self._sources.values())

    def add_source(self, name: str, path) -> Source:
        """Register ``path`` as the table ``name``, after the path allowlist and the name check.

        >>> import pathlib, tempfile
        >>> with tempfile.TemporaryDirectory() as d:
        ...     p = pathlib.Path(d) / "t.csv"
        ...     _ = p.write_text("a\\n1\\n")
        ...     s = Session(allow=[d])
        ...     s.add_source("t", p).name
        ...     s.sources[0].kind
        't'
        'csv'
        """
        if not _NAME.fullmatch(name or ""):
            raise Refused(f"table name `{name}` is not a plain name; use letters, digits and underscores, starting with a letter")
        resolved = check_path(path, self.allow)
        if not resolved.exists():
            raise Refused(f"`{path}` does not exist; pass a Parquet file, a CSV file or a Delta Lake folder that is there")
        if resolved.is_dir() and not is_delta_path(resolved):
            raise Refused(f"`{path}` is a folder, but not a Delta Lake table; pass it without a name to add every table in it")
        if name in self._sources:
            raise Refused(f"table `{name}` is registered twice; give each source its own name")
        kind = "delta" if is_delta_path(resolved) else ("parquet" if resolved.suffix == ".parquet" else "csv")
        source = Source(name=name, path=str(resolved), kind=kind)
        self._sources[name] = source
        return source

    def query(self, sql: str) -> QueryResult:
        """Run one allowed query over the sources it mentions and return the rows that fit the limits.

        The statement allowlist runs first, so writes and DDL never reach the engine; then the query
        runs through the C API and the rows stream in one batch at a time until the row, byte or time
        limit is hit, which is reported as ``truncated``.

        >>> import pathlib, tempfile
        >>> import pyarrow as pa, pyarrow.parquet as pq
        >>> with tempfile.TemporaryDirectory() as d:
        ...     p = pathlib.Path(d) / "t.parquet"
        ...     pq.write_table(pa.table({"a": [1, 2, 3]}), p)
        ...     s = Session(allow=[d], limits=Limits(max_rows=2))
        ...     _ = s.add_source("t", p)
        ...     r = s.query("SELECT a FROM t ORDER BY a")
        ...     (r.num_rows, r.rows, r.truncated, r.truncated_at)
        ...     print(r.table)
        (2, [[1], [2]], True, 'rows')
        a
        -
        1
        2
        ... truncated at the rows limit: showing 2 rows
        """
        check_read_only(sql)
        # The engine opens every table it is given, so one broken file would fail every query.
        text = sql.lower()
        tables = {name: source.path for name, source in self._sources.items() if name.lower() in text}
        try:
            result = _sql._run(sql, tables)
        except _sql.SqlError as e:
            missing = re.match(r"table (\S+) does not exist", str(e))
            if not missing or not self._sources:
                raise
            names = ", ".join(self._sources)
            raise _sql.SqlError(f"table {missing[1].rstrip(',;')} does not exist; the tables here are {names}") from None
        columns = result.columns
        reader = result.to_reader()
        limits = self.limits
        started = time.monotonic()
        rows: list[list] = []
        nbytes = 0
        truncated_at: str | None = None
        for batch in reader:
            room = limits.max_rows - len(rows)
            if room <= 0:
                truncated_at = "rows"
                break
            if nbytes + batch.nbytes > limits.max_bytes:
                truncated_at = "bytes"
                break
            if time.monotonic() - started >= limits.max_seconds:
                truncated_at = "seconds"
                break
            if batch.num_rows > room:
                batch = batch.slice(0, room)
                truncated_at = "rows"
            rows.extend([[jsonable(row[c]) for c in columns] for row in batch.to_pylist()])
            nbytes += batch.nbytes
            if truncated_at == "rows":
                break
        text, cut = render_table(columns, rows, limits.max_bytes)
        if truncated_at is None and cut:
            truncated_at = "bytes"
        if truncated_at is not None:
            text += f"\n... truncated at the {truncated_at} limit: showing {len(rows)} rows"
        return QueryResult(
            columns=columns,
            rows=rows,
            num_rows=len(rows),
            bytes=nbytes,
            truncated=truncated_at is not None,
            truncated_at=truncated_at,
            table=text,
        )
