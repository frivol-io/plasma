import os
import pathlib
import shutil
import subprocess
import sys
import sysconfig

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

# Tier-2 wheels cross-compiled on another host: PLASMA_CROSS_TARGET picks the Blood build
# target and the wheel platform tag of the produced binary (the build host's own tag would
# be wrong). macos-x64 links against macOS 15 (the deployment target Blood emits).
CROSS_TARGETS = {
    "macos-x64": ("macos-x64", "macosx_15_0_x86_64", "libplasma.dylib"),
    "windows-x64": ("windows-x64", "win_amd64", "plasma.dll"),
}


def library_name(cross: str | None) -> str:
    if cross is not None:
        return CROSS_TARGETS[cross][2]
    if sys.platform == "darwin":
        return "libplasma.dylib"
    if sys.platform == "win32":
        return "plasma.dll"
    return "libplasma.so"


class BloodBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        package = pathlib.Path(self.root)
        workspace = package.parent
        if not (workspace / "workspace.blood").exists():
            raise RuntimeError(
                f"{workspace} is not the Plasma repository; build blood-plasma from a checkout of "
                "https://github.com/frivol-io/plasma"
            )
        blood = shutil.which("blood")
        if blood is None:
            raise RuntimeError(
                "blood is not on PATH; install the toolchain pinned in workspace.blood "
                "(see CONTRIBUTING.md) and build again"
            )
        cross = os.environ.get("PLASMA_CROSS_TARGET") or None
        if cross is not None and cross not in CROSS_TARGETS:
            raise RuntimeError(
                f"PLASMA_CROSS_TARGET={cross} is not a known cross target "
                f"({', '.join(sorted(CROSS_TARGETS))})"
            )
        library = library_name(cross)
        out = package / "plasma" / "_lib" / library
        out.parent.mkdir(parents=True, exist_ok=True)
        optimize = [] if version == "editable" else ["--release", "--lto", "full"]
        cmd = [blood, "build", "plasma.capi", *optimize, "--emit", "cdylib", "-o", str(out)]
        if cross is not None:
            cmd += ["--target", CROSS_TARGETS[cross][0]]
        subprocess.run(cmd, cwd=workspace, check=True)
        build_data["artifacts"].append(f"plasma/_lib/{library}")
        build_data["pure_python"] = False
        if cross is not None:
            platform = CROSS_TARGETS[cross][1]
        else:
            platform = sysconfig.get_platform().replace("-", "_").replace(".", "_")
        build_data["tag"] = f"py3-none-{platform}"
