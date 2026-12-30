import pathlib
import shutil
import subprocess
import sys
import sysconfig

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

LIBRARY = "libplasma.dylib" if sys.platform == "darwin" else "libplasma.so"


class BloodBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        package = pathlib.Path(self.root)
        blood = shutil.which("blood")
        if blood is None:
            raise RuntimeError(
                "blood is not on PATH; install the toolchain pinned in workspace.blood "
                "(see CONTRIBUTING.md) and build again"
            )
        # In a repository checkout the workspace is the parent directory; an sdist ships the
        # Blood sources next to pyproject.toml (see the sdist force-include in pyproject.toml).
        if (package / "workspace.blood").exists():
            workspace = package
            subprocess.run([blood, "pkg", "fetch"], cwd=workspace, check=True)
        else:
            workspace = package.parent
        if not (workspace / "workspace.blood").exists():
            raise RuntimeError(
                f"{workspace} is not the Plasma repository; build blood-plasma from a checkout of "
                "https://github.com/frivol-io/plasma or from its sdist"
            )
        out = package / "plasma" / "_lib" / LIBRARY
        out.parent.mkdir(parents=True, exist_ok=True)
        optimize = [] if version == "editable" else ["--release", "--lto", "full"]
        subprocess.run(
            [blood, "build", "plasma.capi", *optimize, "--emit", "cdylib", "-o", str(out)],
            cwd=workspace,
            check=True,
        )
        build_data["artifacts"].append(f"plasma/_lib/{LIBRARY}")
        build_data["pure_python"] = False
        platform = sysconfig.get_platform().replace("-", "_").replace(".", "_")
        build_data["tag"] = f"py3-none-{platform}"
