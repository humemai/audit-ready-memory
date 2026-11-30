One host, 3 repetitions, measured on 27 November 2026 (UTC): 12th Gen Intel(R) Core(TM) i9-12900HK, pinned to cores 0 and 2, turbo off (highest sampled clock 2.5 GHz), no thermal throttling; commit `7f5e3f3`, Python 3.12.13, ArcadeDB 26.11.1.

30 of 30 limit checks met (each operation and size, in each repetition). Correctness: 24 of 24 checks passed, with the same result in all 3 repetitions.

| Events | Operation | Samples per run | Median (ms) | 95th percentile (ms) | Range over 3 runs (ms) | Limit (ms) | Met |
|---:|---|---:|---:|---:|---:|---:|---|
| 1,000 | `append` | 880 | 0.90 | 0.99 | 0.96 to 1.07 | 50 | 3 of 3 |
| 1,000 | `replay` | 20 | 15.89 | 17.31 | 17.11 to 19.43 | 500 | 3 of 3 |
| 1,000 | `recall` | 20 | 21.83 | 28.57 | 25.27 to 28.96 | 750 | 3 of 3 |
| 1,000 | `query` | 20 | 0.11 | 0.13 | 0.12 to 0.13 | 500 | 3 of 3 |
| 1,000 | `open` | 5 | 3.09 | 5.91 | 5.63 to 6.73 | 10,000 | 3 of 3 |
| 10,000 | `append` | 8,800 | 0.93 | 1.05 | 1.04 to 1.07 | 50 | 3 of 3 |
| 10,000 | `replay` | 20 | 173.22 | 178.70 | 178.69 to 178.85 | 2,000 | 3 of 3 |
| 10,000 | `recall` | 20 | 219.43 | 226.22 | 225.79 to 231.48 | 2,500 | 3 of 3 |
| 10,000 | `query` | 20 | 0.15 | 10.57 | 1.10 to 10.89 | 500 | 3 of 3 |
| 10,000 | `open` | 5 | 3.10 | 4.77 | 4.25 to 5.41 | 10,000 | 3 of 3 |

Median and 95th percentile are the median over the 3 runs of each run's own figure; the range is the lowest and highest 95th percentile of the runs.
