- Date: 2026-12-30
- Machine: Apple M4, 10 cores, 16 GiB memory
- OS: macOS-15.7.3-arm64-arm-64bit
- Plasma: 7be356c44ef477c02f3d0ec6193986f6e58b97d8
- Compiler: blood 0.0.28 (#43475fb3, store vintage #b6a0044a), --release
- Data: TPC-H scale factor 1, parquet
- Runs: median of 5 after one warm-up, workers: one per core
- Tables: read from their files in every run

The 8 tables stay in parquet files; each run reads them.

| Query | Result | Median (ms) | Fastest (ms) | Slowest (ms) | Rows |
|---|---|---|---|---|---|
| 1 | ok | 211.5 | 206.8 | 217.4 | 4 |
| 2 | ok | 43.7 | 43.6 | 45.3 | 100 |
| 3 | ok | 88.0 | 87.8 | 90.3 | 10 |
| 4 | ok | 62.5 | 61.4 | 64.4 | 5 |
| 5 | ok | 105.6 | 100.6 | 124.2 | 5 |
| 6 | ok | 42.9 | 40.1 | 44.6 | 1 |
| 7 | ok | 195.7 | 181.5 | 207.4 | 4 |
| 8 | ok | 124.8 | 109.4 | 129.6 | 2 |
| 9 | ok | 271.9 | 172.5 | 324.1 | 175 |
| 10 | ok | 150.8 | 136.2 | 154.8 | 20 |
| 11 | ok | 44.3 | 40.2 | 83.8 | 1048 |
| 12 | ok | 82.4 | 73.0 | 110.9 | 2 |
| 13 | ok | 117.4 | 109.7 | 125.6 | 42 |
| 14 | ok | 46.7 | 45.8 | 52.4 | 1 |
| 15 | ok | 71.6 | 67.5 | 75.3 | 1 |
| 16 | ok | 67.6 | 64.6 | 74.0 | 18314 |
| 17 | ok | 123.2 | 116.5 | 130.8 | 1 |
| 18 | ok | 167.5 | 161.6 | 187.0 | 57 |
| 19 | ok | 154.0 | 153.6 | 160.4 | 1 |
| 20 | ok | 112.5 | 102.9 | 119.4 | 186 |
| 21 | ok | 169.8 | 169.0 | 179.1 | 100 |
| 22 | ok | 42.1 | 39.3 | 46.0 | 7 |

22 of 22 queries gave the right answer.

Peak memory: 2.12 GiB
