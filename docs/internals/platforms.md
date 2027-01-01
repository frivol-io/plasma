# Supported platforms

Plasma ships as the Python package `blood-plasma`: one wheel per platform containing `libplasma`
(the C API from `pkg/bindings/capi`, built by the Blood compiler) plus the `ctypes` binding. This page
lists which platforms we build and test, in which CI jobs, and what the native dependencies are.

## Tiers

| Platform | Wheel tag | CI | Release wheel |
|---|---|---|---|
| Linux x86_64 | `manylinux_2_28_x86_64` | required (`ci.yml`) | yes |
| Linux arm64 | `manylinux_2_28_aarch64` | required (`ci.yml`) | yes |
| macOS arm64 | `macosx_11_0_arm64` | required (`ci.yml`, see #199 for the runner queue workaround) | yes |
| macOS x64 (Intel) | `macosx_15_0_x86_64` | tier 2, non-blocking (`ci-tier2.yml`) | yes, cross-compiled |
| Windows x64 | `win_amd64` | tier 2, non-blocking (`ci-tier2.yml`) | best effort (allow-failure) |

**Tier 1** platforms run the full `pre-commit` and `pre-push` stages in `.github/workflows/ci.yml`
and their wheels are required for a release to publish. **Tier 2** platforms
([#162](https://github.com/frivol-io/plasma/issues/162)) run in `.github/workflows/ci-tier2.yml`
with `continue-on-error: true`, so a tier-2 failure never blocks merging; their wheels are built in
the `release.yml` matrix like tier-1 ones.

### macOS x64

There is no prebuilt Blood toolchain for Darwin x86_64
([anomalyco/blood#14096](https://github.com/anomalyco/blood/issues/14096)), so macOS x64 is
cross-compile only: the wheel is built on an arm64 runner (`macos-15`) with
`blood build plasma.capi --target macos-x64` (the `PLASMA_CROSS_TARGET` environment variable makes
`python/hatch_build.py` pass `--target` and tag the wheel `macosx_15_0_x86_64`, the deployment target
the emitted Mach-O carries). The `ci-tier2.yml` job then installs that wheel on a real Intel runner
(`macos-15-intel`) and runs a query plus the Python test suite against it. The x64 library needs
macOS 15 or newer.

### Windows x64

The Blood release ships a `windows-x86_64` toolchain zip, but `install.sh` has no Windows path
and the archive is not self-contained yet
([anomalyco/blood#1442](https://github.com/anomalyco/blood/issues/1442)), so `.github/actions/setup-blood`
fetches the zip directly on `windows-2022` runners (sha256-verified against the release `SHA256SUMS.txt`).
`blood.exe` itself runs there, but `blood pkg fetch` currently fails on `tls.awslc`'s pinned
`awslc-5.19.0-1-windows-x64.zip` ("failed to inspect native archive"), so no package cache and no
build yet — that is the one prebuilt that does not work on Windows today. Blood on Windows is
experimental, so the windows-x64 jobs (CI and release build/smoke) run with `continue-on-error` until
that upstream issue lands; the wheel would be tagged `win_amd64` and bundle `plasma/_lib/plasma.dll`.

## Native dependencies

A default build links no system libraries and needs no pkg-config: the only native code is the C
sources of the bindings (`raw.c`, `stream.c` in `pkg/bindings/capi`, `driver.c` in
`pkg/bindings/adbc`), which Blood compiles with its own clang for the selected `--target`.
Blood's supported build targets include `macos-arm64`, `macos-x64`, `linux-x64`, `linux-arm64`,
`windows-x64`, `windows-arm64` and the wasm/ios/android targets.

The one optional FFI dependency is the aws-lc TLS transport in `pkg/libs/awslc` (selected with
`TlsBackend.AwsLc` for remote stores). It uses Blood's `tls.awslc` package, whose pinned prebuilt
archives from [anomalyco/awslc](https://github.com/anomalyco/awslc) (`v5.19.0-1`) are published for
`linux-x64`, `linux-arm64`, `macos-arm64`, `macos-x64`, `windows-x64`, `ios-arm64`, `ios-sim-arm64`
and `android-arm64`. The `macos-x64` archive is fetchable (the cross-compile host pulls the arm64
one, and the x64 archive exists for when a darwin-x64 toolchain appears), but on `windows-2022`
`blood pkg fetch` currently fails to inspect the `windows-x64` zip — the single prebuilt that does
not work on Windows today, and the reason the windows-x64 jobs are allow-failure
(anomalyco/blood#1442). If a future dependency needs a system library discovered via pkg-config,
that support is still missing upstream
([anomalyco/blood#13068](https://github.com/anomalyco/blood/issues/13068)).

## How the wheel tag is chosen

`python/hatch_build.py` tags each wheel `py3-none-<platform>`: the build host's platform
(`sysconfig.get_platform()`) for native builds, or the cross target's tag when
`PLASMA_CROSS_TARGET` is set (`macos-x64` → `macosx_15_0_x86_64`, `windows-x64` → `win_amd64`).
Linux wheels are retagged to `manylinux_2_28` with `auditwheel repair` in `release.yml`. The sdist
carries the Blood sources, so `pip install --no-binary :all: blood-plasma` rebuilds `libplasma` on any
platform that has the Blood toolchain on `PATH`.

See [Release process](release.md) for how to add another platform to the matrices.
