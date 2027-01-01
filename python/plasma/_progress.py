"""A progress bar for queries that take a while."""

import contextlib
import contextvars
import ctypes
import sys
import threading
import time

from plasma import _native

_WAIT = 0.5
_EVERY = 0.1
_WIDTH = 30
_active = contextvars.ContextVar("plasma_progress", default=None)


class progress:
    """Show a progress bar for each query in the ``with`` block that takes longer than half a second.

    The bar shows how many of the rows that the query has to read are done, and which step of the plan
    (pipeline) runs. It goes to ``file``, or to ``sys.stderr``.

    >>> import plasma as pm
    >>> lf = pm.DataFrame({"qty": [2, 5, 3]}).lazy().filter(pm.col("qty") > 2)
    >>> with pm.progress():
    ...     rows = lf.collect().to_pylist()
    >>> rows
    [{'qty': 5}, {'qty': 3}]
    """

    def __init__(self, *, file=None):
        """Use ``file``, which needs ``write`` and ``flush``, for the bars.

        >>> import io, plasma as pm
        >>> out = io.StringIO()
        >>> with pm.progress(file=out):
        ...     pm.sql("SELECT 1 AS one").num_rows
        1
        >>> out.getvalue()
        ''
        """
        self._file = file
        self._tokens = []

    def __enter__(self):
        self._tokens.append(_active.set(self))
        return self

    def __exit__(self, *_):
        _active.reset(self._tokens.pop())


class Tracker:
    """Follows one query. ``handle`` goes into its request, and is 0 outside a :class:`progress` block.

    >>> from plasma._progress import Tracker
    >>> Tracker().handle
    0
    """

    def __init__(self):
        """Open a handle if a :class:`progress` block is active.

        >>> from plasma._progress import Tracker, progress
        >>> with progress():
        ...     tracker = Tracker()
        >>> tracker.handle > 0
        True
        """
        self.handle = 0
        self._options = _active.get()
        if self._options is not None:
            handle = ctypes.c_uint64()
            error = ctypes.create_string_buffer(256)
            if not _native.call("plasma_progress_open", ctypes.byref(handle), error, len(error)):
                self.handle = handle.value

    @contextlib.contextmanager
    def shown(self):
        """Show the bar while the block runs, if it takes long enough.

        >>> from plasma._progress import Tracker
        >>> with Tracker().shown():
        ...     print("running")
        running
        """
        if not self.handle:
            yield
            return
        self._started = time.monotonic()
        self._drawn = 0
        done = threading.Event()
        thread = threading.Thread(target=self._follow, args=(done,), name="plasma-progress", daemon=True)
        thread.start()
        finished = False
        try:
            yield
            finished = True
        finally:
            done.set()
            thread.join()
            if self._drawn:
                if finished:
                    self._draw()
                self._write("\n")

    def _follow(self, done):
        wait = _WAIT
        while not done.wait(wait):
            wait = _EVERY
            self._draw()

    def _draw(self):
        counts = self._read()
        if counts and counts[0]:
            line = _line(counts, time.monotonic() - self._started)
            self._write("\r" + line.ljust(self._drawn))
            self._drawn = max(self._drawn, len(line))

    def _write(self, text):
        file = self._options._file or sys.stderr
        file.write(text)
        file.flush()

    def _read(self):
        counts = [ctypes.c_uint64() for _ in range(4)]
        if not _native.call("plasma_progress_read", self.handle, *map(ctypes.byref, counts)):
            return None
        return tuple(c.value for c in counts)

    def close(self) -> None:
        """Free the handle. Closing twice does nothing.

        >>> from plasma._progress import Tracker
        >>> Tracker().close()
        """
        if self.handle:
            _native.call("plasma_progress_close", self.handle)
            self.handle = 0

    def __del__(self):
        self.close()


def _line(counts, seconds) -> str:
    pipelines, finished, rows, rows_done = counts
    share = rows_done / rows if rows else finished / pipelines
    what = "rows read" if rows else "steps done"
    full = int(share * _WIDTH)
    step = min(finished + 1, pipelines)
    return f"[{'#' * full}{'.' * (_WIDTH - full)}] {int(share * 100):3d}% of the {what}, step {step} of {pipelines}, {seconds:.1f} s"
