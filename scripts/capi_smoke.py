import ctypes
import pathlib
import subprocess
import sys

suffix = "dylib" if sys.platform == "darwin" else "so"
build = pathlib.Path("build")
build.mkdir(exist_ok=True)
library = build / f"libplasma.{suffix}"
header = build / "plasma.h"
snapshots = pathlib.Path("pkg/bindings/capi/abi")

subprocess.run(
    ["blood", "build", "plasma.capi", "--emit", "cdylib", "--emit-header", str(header), "-o", str(library)],
    check=True,
)

declarations = [line for line in header.read_text().splitlines() if line.startswith("extern") and "plasma_" in line]
if not declarations:
    sys.exit(f"{header} declares no plasma_ functions: check the @export functions in pkg/bindings/capi")

lib = ctypes.CDLL(str(library.resolve()))
lib.plasma_abi_version.restype = ctypes.c_uint32
version = lib.plasma_abi_version()
snapshot = snapshots / f"v{version}.h"
current = "\n".join(declarations) + "\n"

if not snapshot.exists():
    sys.exit(
        f"plasma_abi_version() is {version} but {snapshot} is missing. If you bumped the version on purpose, "
        f"save the new declarations: grep '^extern .*plasma_' {header} > {snapshot}"
    )
if snapshot.read_text() != current:
    sys.exit(
        f"the plasma_ declarations in {header} differ from {snapshot}. Bump plasma_abi_version in "
        "pkg/bindings/capi/lib.blood and ABI_VERSION in python/plasma/_native.py, then save the new "
        f"declarations: grep '^extern .*plasma_' {header} > {snapshots}/v{version + 1}.h"
    )
print(f"{library}: plasma_abi_version() = {version}, declarations match {snapshot}")
