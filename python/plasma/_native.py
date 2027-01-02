import ctypes
import functools
import pathlib
import sys
import threading

ABI_VERSION = 14
LIBRARY = pathlib.Path(__file__).parent / "_lib" / (
    {"darwin": "libplasma.dylib", "win32": "plasma.dll"}.get(sys.platform, "libplasma.so")
)

_thread = threading.local()


class EngineError(RuntimeError):
    """A call into ``libplasma`` stopped on a Blood trap.

    ``code`` is the value of ``blood_last_trap_code()``; the message names the trap and where it
    happened.

    >>> from plasma._native import EngineError
    >>> e = EngineError("boom", 42)
    >>> e.code
    42
    """

    def __init__(self, message: str, code: int) -> None:
        """Create the error with the trap ``message`` and ``code``.

        >>> from plasma._native import EngineError
        >>> str(EngineError("boom", 1))
        'boom'
        """
        super().__init__(message)
        self.code = code


@functools.cache
def library() -> ctypes.CDLL:
    """Load and return the bundled ``libplasma`` CDLL, checking the ABI version.

    The cache runs the load once even when several threads race for it.

    >>> from plasma import _native
    >>> _native.library() is _native.library()
    True
    """
    if not LIBRARY.exists():
        raise ImportError(
            f"{LIBRARY} is missing; reinstall blood-plasma (from a checkout: "
            "`uv sync --reinstall-package blood-plasma` with blood on PATH)"
        )
    lib = ctypes.CDLL(str(LIBRARY))
    lib.blood_thread_enter.restype = ctypes.c_int32
    lib.blood_last_trap_code.restype = ctypes.c_int32
    lib.blood_last_trap_msg.restype = ctypes.c_char_p
    lib.plasma_abi_version.restype = ctypes.c_uint32
    lib.plasma_last_error_code.restype = ctypes.c_uint32
    lib.plasma_last_error_code.argtypes = []
    lib.plasma_arrow_roundtrip.restype = ctypes.c_uint64
    lib.plasma_arrow_roundtrip.argtypes = [ctypes.c_uint64] * 6 + [ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_sql.restype = ctypes.c_uint64
    lib.plasma_sql.argtypes = [ctypes.c_char_p, ctypes.c_size_t] + [ctypes.c_void_p, ctypes.c_size_t] * 2 + [ctypes.c_uint64] * 4 + [ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_frame.restype = ctypes.c_uint64
    lib.plasma_frame.argtypes = [ctypes.c_char_p, ctypes.c_size_t] + [ctypes.c_void_p, ctypes.c_size_t] * 2 + [ctypes.c_uint64] * 4 + [ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_frame_sink.restype = ctypes.c_uint64
    lib.plasma_frame_sink.argtypes = [ctypes.c_char_p, ctypes.c_size_t] + [ctypes.c_void_p, ctypes.c_size_t] * 2 + [ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_frame_explain.restype = ctypes.c_uint64
    lib.plasma_frame_explain.argtypes = [ctypes.c_char_p, ctypes.c_size_t] + [ctypes.c_void_p, ctypes.c_size_t] * 2 + [ctypes.c_void_p, ctypes.c_size_t] * 2
    lib.plasma_sql_script.restype = ctypes.c_uint64
    lib.plasma_sql_script.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_sql_open.restype = ctypes.c_uint64
    lib.plasma_sql_open.argtypes = [ctypes.c_char_p, ctypes.c_size_t] + [ctypes.c_void_p, ctypes.c_size_t] * 2 + [ctypes.POINTER(ctypes.c_uint64), ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_session_open.restype = ctypes.c_uint64
    lib.plasma_session_open.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint64), ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_session_sql_open.restype = ctypes.c_uint64
    lib.plasma_session_sql_open.argtypes = lib.plasma_sql_open.argtypes
    lib.plasma_session_close.restype = None
    lib.plasma_session_close.argtypes = [ctypes.c_uint64]
    lib.plasma_result_schema.restype = ctypes.c_uint64
    lib.plasma_result_schema.argtypes = [ctypes.c_uint64] * 4 + [ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_result_rows.restype = ctypes.c_uint64
    lib.plasma_result_rows.argtypes = [ctypes.c_uint64, ctypes.POINTER(ctypes.c_uint64), ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_result_next.restype = ctypes.c_uint64
    lib.plasma_result_next.argtypes = [ctypes.c_uint64] * 4 + [ctypes.POINTER(ctypes.c_bool), ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_result_stream.restype = ctypes.c_uint64
    lib.plasma_result_stream.argtypes = [ctypes.c_uint64] * 2 + [ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_result_close.restype = None
    lib.plasma_result_close.argtypes = [ctypes.c_uint64]
    lib.plasma_progress_open.restype = ctypes.c_uint64
    lib.plasma_progress_open.argtypes = [ctypes.POINTER(ctypes.c_uint64), ctypes.c_void_p, ctypes.c_size_t]
    lib.plasma_progress_read.restype = ctypes.c_bool
    lib.plasma_progress_read.argtypes = [ctypes.c_uint64] + [ctypes.POINTER(ctypes.c_uint64)] * 4
    lib.plasma_progress_close.restype = None
    lib.plasma_progress_close.argtypes = [ctypes.c_uint64]
    version = lib.plasma_abi_version()
    if version != ABI_VERSION:
        raise ImportError(f"{LIBRARY} has C API version {version}, expected {ABI_VERSION}; reinstall blood-plasma")
    return lib


def _enter_thread(lib: ctypes.CDLL) -> None:
    if getattr(_thread, "entered", False):
        return
    status = lib.blood_thread_enter()
    if status:
        raise EngineError(f"blood_thread_enter failed with status {status}", status)
    _thread.entered = True


def call(name: str, *args):
    """Call ``name`` in ``libplasma`` and raise :class:`EngineError` if it trapped.

    Safe to call from several Python threads at once, with or without the GIL: ctypes releases
    the GIL for the duration of the call (a free-threaded build has none to release), and the
    C API takes concurrent calls — every thread registers with ``blood_thread_enter`` once
    (``_enter_thread``), ``blood_last_trap_code``/``msg`` read this thread's trap record, and a
    result handle is claimed by one thread at a time — so no lock is needed here.

    >>> from plasma import _native
    >>> _native.call("plasma_abi_version") == _native.ABI_VERSION
    True
    """
    lib = library()
    _enter_thread(lib)
    result = getattr(lib, name)(*args)
    code = lib.blood_last_trap_code()
    if code:
        message = (lib.blood_last_trap_msg() or b"").decode(errors="replace")
        raise EngineError(f"{name} stopped: {message}", code)
    return result


def abi_version() -> int:
    """Version of the C API in the bundled ``libplasma``.

    >>> from plasma import _native
    >>> _native.abi_version() == _native.ABI_VERSION
    True
    """
    return call("plasma_abi_version")
