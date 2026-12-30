"""A Delta Lake table as a query source: ``pm.DeltaTable(path)`` in ``pm.sql`` and ``pm.scan_delta``."""

import datetime
import os


class DeltaTable:
    """A Delta Lake table to read: its folder, and optionally what version of it to read.

    ``version`` is a commit number, ``at`` a time (a ``datetime`` or an RFC 3339 string such as
    ``"2026-01-31T12:00:00Z"``); the newest version committed at that time is read. Without either,
    the newest version is read.

    >>> import plasma as pm
    >>> pm.DeltaTable("/data/events").path
    '/data/events'
    >>> pm.DeltaTable("/data/events", version=3).version
    3
    """

    __slots__ = ("_path", "_version", "_at")

    def __init__(self, path, *, version: int | None = None, at: datetime.datetime | str | None = None):
        """Wrap the table at ``path``; see the class docstring.

        >>> import plasma as pm
        >>> t = pm.DeltaTable("/data/events", at="2026-01-31T12:00:00Z")
        >>> t.at
        '2026-01-31T12:00:00Z'
        """
        if version is not None and at is not None:
            raise ValueError("give either version or at, not both")
        if version is not None and version < 0:
            raise ValueError(f"version must be 0 or more, got {version}")
        self._path = os.fspath(path)
        self._version = version
        self._at = _rfc3339(at) if at is not None else None

    @property
    def path(self) -> str:
        """The folder of the table.

        >>> import plasma as pm
        >>> pm.DeltaTable("/data/events").path
        '/data/events'
        """
        return self._path

    @property
    def version(self) -> int | None:
        """The version to read, or ``None`` for the newest.

        >>> import plasma as pm
        >>> pm.DeltaTable("/data/events", version=2).version
        2
        """
        return self._version

    @property
    def at(self) -> str | None:
        """The time to read at, in RFC 3339 form, or ``None``.

        >>> import plasma as pm
        >>> pm.DeltaTable("/data/events", at="2026-01-31T12:00:00Z").at
        '2026-01-31T12:00:00Z'
        """
        return self._at

    def _source(self, name: str) -> dict:
        out = {"name": name, "path": self._path}
        if self._version is not None:
            out["version"] = self._version
        if self._at is not None:
            out["at"] = self._at
        return out

    def __repr__(self) -> str:
        """A short description of the table.

        >>> import plasma as pm
        >>> pm.DeltaTable("/data/events", version=3)
        <plasma.DeltaTable: /data/events at version 3>
        """
        where = f" at version {self._version}" if self._version is not None else (f" at {self._at}" if self._at is not None else "")
        return f"<plasma.DeltaTable: {self._path}{where}>"


def is_delta_path(path) -> bool:
    """Whether ``path`` is the folder of a Delta table, the one that has a ``_delta_log`` folder.

    >>> import tempfile, os
    >>> from plasma._delta import is_delta_path
    >>> with tempfile.TemporaryDirectory() as d:
    ...     is_delta_path(d)
    False
    """
    path = os.fspath(path)
    return os.path.isdir(path) and os.path.isdir(os.path.join(path, "_delta_log"))


def _rfc3339(at) -> str:
    if isinstance(at, datetime.datetime):
        if at.tzinfo is None:
            at = at.replace(tzinfo=datetime.timezone.utc)
        return at.isoformat()
    return str(at)
