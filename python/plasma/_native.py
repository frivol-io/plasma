import ctypes
import functools
import pathlib
import sys

ABI_VERSION = 1
LIBRARY = pathlib.Path(__file__).parent / "_lib" / ("libplasma.dylib" if sys.platform == "darwin" else "libplasma.so")


class EngineError(RuntimeError):
    pass


@functools.cache
def library() -> ctypes.CDLL:
    if not LIBRARY.exists():
        raise ImportError(
            f"{LIBRARY} is missing; reinstall blood-plasma (from a checkout: "
            "`uv sync --reinstall-package blood-plasma` with blood on PATH)"
        )
    lib = ctypes.CDLL(str(LIBRARY))
    lib.blood_last_trap_code.restype = ctypes.c_int32
    lib.blood_last_trap_msg.restype = ctypes.c_char_p
    lib.plasma_abi_version.restype = ctypes.c_uint32
    lib.plasma_arrow_roundtrip.restype = ctypes.c_uint64
    lib.plasma_arrow_roundtrip.argtypes = [ctypes.c_uint64] * 6 + [ctypes.c_void_p, ctypes.c_size_t]
    version = lib.plasma_abi_version()
    if version != ABI_VERSION:
        raise ImportError(f"{LIBRARY} has C API version {version}, expected {ABI_VERSION}; reinstall blood-plasma")
    return lib


def call(name: str, *args):
    lib = library()
    result = getattr(lib, name)(*args)
    code = lib.blood_last_trap_code()
    if code:
        message = (lib.blood_last_trap_msg() or b"").decode(errors="replace")
        raise EngineError(f"{name} trapped with code {code}: {message}")
    return result


def abi_version() -> int:
    """Version of the C API in the bundled ``libplasma``.

    >>> from plasma import _native
    >>> _native.abi_version() == _native.ABI_VERSION
    True
    """
    return call("plasma_abi_version")
