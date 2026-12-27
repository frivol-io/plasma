# Benchmarks

Plasma is measured against other leading engines on the same machine, with the same data and settings.

| Suite | Scale | Status |
|---|---|---|
| Micro-benchmarks (`bench_*` in `pkg/**`) | n/a | `blood bench` |
| TPC-H | SF1, SF10, SF100 | planned (M1: SF1) |
| ClickBench | full | planned (M2) |
| H2O db-benchmark (groupby, join) | 0.5 GB to 50 GB | planned (M2) |

## Kernel baseline

Median time per call on 4096 rows, from `blood bench pkg/core/kernels` (`-O3`) on an Apple M4,
macOS 15, Blood 0.0.25. "Before" is the row-by-row code these fast paths replaced (#35).

| Benchmark | Before (ns) | After (ns) | Speedup |
|---|---|---|---|
| `bench_add_i64` | 2212 | 1084 | 2.0x |
| `bench_add_f64` | 3554 | 1256 | 2.8x |
| `bench_compare_i64` | 14575 | 5344 | 2.7x |
| `bench_compare_scalar_f64` | 17036 | 5386 | 3.2x |
| `bench_filter_i64` | 17938 | 6594 | 2.7x |
| `bench_sum_i64` | 12099 | 1568 | 7.7x |

These loops are written without branches so the compiler vectorizes them, rather than with
`std.simd`, which has no 64-bit integer vectors yet (anomalyco/blood#740).

Rules: report median of several runs after a warm-up, publish hardware and versions with every
result, and never compare numbers from different machines. Results are published in the docs.
