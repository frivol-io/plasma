# `bench/`

Benchmark harness and runners for the engines Plasma is compared with. A benchmark result is
only valid with the machine, OS, Plasma commit, competitor versions and data scale recorded next
to it. The `ci:bench`
label runs benchmarks on a PR and compares them with `main`; regressions above 5% block merging
unless a maintainer adds `perf:accepted` with a reason.
