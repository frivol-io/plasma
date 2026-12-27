import ctypes
import pathlib
import subprocess
import sys

suffix = "dylib" if sys.platform == "darwin" else "so"
build = pathlib.Path("build")
build.mkdir(exist_ok=True)
library = build / f"libplasma.{suffix}"
header = build / "plasma.h"

subprocess.run(
    ["blood", "build", "plasma.capi", "--emit", "cdylib", "--emit-header", str(header), "-o", str(library)],
    check=True,
)

if not header.stat().st_size:
    sys.exit(f"{header} is empty: check the @export functions in pkg/bindings/capi")

lib = ctypes.CDLL(str(library.resolve()))
lib.plasma_abi_version.restype = ctypes.c_uint32
version = lib.plasma_abi_version()
if version != 1:
    sys.exit(f"plasma_abi_version() returned {version}, expected 1")
print(f"{library}: plasma_abi_version() = {version}")
