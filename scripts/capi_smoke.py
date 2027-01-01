import ctypes
import os
import pathlib
import re
import subprocess
import sys

suffix = {"darwin": "dylib", "win32": "dll"}.get(sys.platform, "so")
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
page = pathlib.Path("docs/internals/c-api.md")
text = page.read_text()
undocumented = [name for name in re.findall(r"\b(plasma_\w+)\(", current) if f"`{name}`" not in text]
if undocumented:
    sys.exit(f"{page} does not describe {', '.join(undocumented)}; add them to its tables")

example = build / "example.c"
example.write_text(re.search(r"```c\n(.*?)```", text, re.S)[1])
program = build / "example"
subprocess.run(
    ["cc", "-Wall", "-Werror", str(example), f"-I{build}", f"-L{build}", "-lplasma", f"-Wl,-rpath,{build.resolve()}", "-o", str(program)],
    check=True,
)
output = subprocess.run([str(program.resolve())], env={**os.environ, "LD_LIBRARY_PATH": str(build.resolve()), "DYLD_LIBRARY_PATH": str(build.resolve())}, capture_output=True, text=True)
if output.returncode or output.stdout != "42\n":
    sys.exit(f"the example in {page} exited with {output.returncode} and printed {output.stdout!r} {output.stderr!r}, expected 42")
print(f"{library}: plasma_abi_version() = {version}, declarations match {snapshot}")
