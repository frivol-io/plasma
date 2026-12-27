# Benchmarks

Plasma is measured against other leading engines on the same machine, with the same data and settings.

| Suite | Scale | Status |
|---|---|---|
| Micro-benchmarks (`bench_*` in `pkg/**`) | n/a | `blood bench` |
| TPC-H | SF1, SF10, SF100 | planned (M1: SF1) |
| ClickBench | full | planned (M2) |
| H2O db-benchmark (groupby, join) | 0.5 GB to 50 GB | planned (M2) |

Rules: report median of several runs after a warm-up, publish hardware and versions with every
result, and never compare numbers from different machines. Results are published in the docs.
