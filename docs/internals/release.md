# Release process

Plasma ships as the Python package `blood-plasma` (`pip install blood-plasma`, `import plasma as pm`).
A release is a git tag, nothing more: pushing `vX.Y.Z` runs `.github/workflows/release.yml`, which builds
the wheels and the sdist, smoke-tests every wheel on its own platform, publishes to PyPI with trusted
publishing (OIDC, no stored tokens) and attaches the artifacts to the GitHub release. The version is the
tag without the `v`; it is stamped into `python/pyproject.toml` at build time, and `plasma.__version__`
reads it back from the installed distribution's metadata.

## Checklist for cutting a release

1. `main` is green in CI (the `ci` workflow on the `main` push).
2. Tag the release commit and push the tag:

   ```sh
   git tag v0.1.0 main
   git push origin v0.1.0
   ```

3. Watch the `release` workflow. It fails loudly: a red job means nothing was published (the publish
   job runs last and needs every build and smoke job).
4. Verify: the GitHub release `v0.1.0` has the git-cliff notes plus the wheels and the sdist attached,
   and `pip install blood-plasma==0.1.0` works from a clean environment on each tier-1 platform.
5. If the run failed, fix the cause, delete the tag (`git push --delete origin v0.1.0 && git tag -d v0.1.0`)
   and push it again. PyPI and TestPyPI keep uploaded files forever, so a re-release needs a new version.

## Dry runs

Run the `release` workflow manually (Actions, then `release`, then "Run workflow") on any ref. By default
`dry_run` is true: the run builds all wheels and the sdist, smoke-tests each wheel on its own runner and
publishes to **TestPyPI** (environment `testpypi`), without touching the GitHub release. Set `dry_run` to
false only as a maintainer to publish to the real PyPI from a branch. The `version` input overrides the
built version (default on a manual run: `0.0.0.dev<utc timestamp>`, so repeated dry runs never collide on
TestPyPI) and `project_name` overrides the distribution name (see below).

## One-time PyPI setup (blocked on #10)

Trusted publishing needs, once per repository:

- GitHub environments `pypi` and `testpypi` (Settings, Environments), each with a trusted publisher:
  owner `frivol-io`, repository `frivol-io/plasma`, workflow `.github/workflows/release.yml`, job `publish`.
- The GitHub environment `release` for the notes job.
- The project on PyPI. The import name is `plasma`, but that PyPI name is taken by an abandoned package,
  so the distribution is named `blood-plasma` (#10 reserves it and files the PEP 541 request for `plasma`).
  #10 is still open: until `blood-plasma` exists on PyPI, publishing fails at the upload step with an
  "unverified publisher" / "project not found" error. When #10 lands, nothing in the workflow changes; to
  switch to the `plasma` name later, change `name` in `python/pyproject.toml` (or pass the `project_name`
  input on a manual run) and update `plasma.__version__`'s metadata lookup in `python/plasma/__init__.py`.

## How the artifacts are built

Each tier-1 platform builds its wheel natively on its own runner (Linux x86_64 and arm64, macOS arm64 —
the tier-1 set in [the design notes](design.md#python-through-a-stable-c-api)):

1. `./.github/actions/setup-blood` installs the Blood toolchain pinned in `workspace.blood` and runs
   `blood pkg fetch`; a separate step fails the job unless `blood --version` reports exactly that pin.
2. `uv build --project python --wheel` runs hatchling, whose custom hook (`python/hatch_build.py`) compiles
   `libplasma` with `blood build plasma.capi --release --lto full` (the same flags as the benchmarks, see
   [release builds](design.md#design-release-builds)) and tags the wheel `py3-none-<platform>`. Because
   the engine is reached through `ctypes`, one wheel per platform serves every CPython 3.11+, including
   the free-threaded builds.
3. On Linux, `auditwheel repair` retags the wheel to `manylinux_2_28` (PyPI rejects plain `linux_*` tags)
   and vendors any non-system libraries.
4. The `smoke` job downloads each wheel, installs it into a clean venv on that platform's runner and runs
   one SQL query through the C API.

The sdist is built once on Linux. It ships the Blood sources (`pkg/`, `bench/`, `tests/delta`, `tests/s3`,
`workspace.blood`, `package.lock`, via the `force-include` in `python/pyproject.toml`), so
`pip install --no-binary :all: blood-plasma` rebuilds `libplasma` from the sdist with only `blood` on
`PATH` — the build hook detects the sdist layout and runs `blood pkg fetch` itself.

## Adding a platform

Tier-1 platforms (Linux x86_64 and arm64, macOS arm64) build natively on their own runners. Tier-2
platforms ([#162](https://github.com/frivol-io/plasma/issues/162), see [Supported platforms](platforms.md))
are in the matrices too: macOS x64 cross-compiles on an arm64 runner (`cross_target: macos-x64`, which
sets `PLASMA_CROSS_TARGET` so the build hook passes `--target macos-x64` and tags the wheel
`macosx_15_0_x86_64`) and is smoke-tested on `macos-15-intel`; Windows x64 builds on `windows-2022`
with `allow_failure: true` until the Blood toolchain is self-contained there
(anomalyco/blood#1442). To add another platform, add a line to both the `build` and `smoke`
matrices in `release.yml`, for example:

```yaml
- { name: macos-x64, os: macos-15, manylinux: "", cross_target: macos-x64 }
```

Linux entries need a `manylinux` tag for the `auditwheel` step; macOS and Windows entries leave it
empty. Native builds on a new host need no extra field — the wheel is tagged from the build host.
