# `bench/`

Benchmark harness and runners for the engines Plasma is compared with. A benchmark result is
only valid with the machine, OS, Plasma commit, competitor versions and data scale recorded next
to it; `bench/compare` records the versions and settings of the other engines the same way, and
`bench/results/render.py` turns the saved records into the published Markdown results page. The
`ci:bench`
label runs benchmarks on a PR and compares them with `main`; regressions above 5% block merging
unless a maintainer adds `perf:accepted` with a reason. The TPC-H part of that is the
`bench-tpch` workflow (`.github/workflows/bench-tpch.yml`): SF1 on hosted runners for `ci:bench`
PRs and nightly on `main`, gated on a >5% total regression against the base branch run on the same
runner in the same workflow (a committed baseline in `bench/results/tpch/` is only a fallback when
that run is unavailable), with the per-query table as a PR comment; see
bench/README.md, "TPC-H in CI". It also smoke-runs `bench/compare` on a
tiny data set (`tests/bench/test_compare.py`), and the out-of-core, streaming and real-world suites
(`tests/bench/test_outofcore.py`, `tests/bench/test_streaming.py` and
`tests/bench/test_realworld.py`).
