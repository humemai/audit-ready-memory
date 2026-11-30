# Benchmark results

- measured_at: `2026-11-27T21:07:18+00:00`
- system: `Linux x86_64`
- cpu_count: `20`
- python: `3.12.13`
- arcadedb: `26.11.1`
- audit_ready_memory: `0.0.3.dev19`
- dataset: `neighbourhood-261009.jsonl`
- dataset_sha256: `63e325a5479947b4a6b7ca8d18d051661bdceebf901268fd29cab8bd29f37a83`

## Correctness

| task | check | cases | failures | passed |
|---|---|---|---|---|
| consistency | the log has the expected number of events | 300 | 0 | pass |
| consistency | each recall returns the expected items in order | 56 | 0 | pass |
| consistency | replayed state matches the reference | 12 | 0 | pass |
| retention | each sweep deletes exactly what was due | 3 | 0 | pass |
| consistency | seq is gapless and increasing | 1 | 0 | pass |
| consistency | NEXT edges match the reference | 1 | 0 | pass |
| consistency | RECALLED edges match the reference | 1 | 0 | pass |
| consistency | DELETED edges match the reference | 1 | 0 | pass |
| replay | a past point replays to the state it had then | 12 | 0 | pass |
| replay | state matches the documented output | 12 | 0 | pass |
| replay | one documented output per checkpoint | 1 | 0 | pass |
| replay | replaying twice gives the same state | 1 | 0 | pass |
| replay | the exported log rebuilds the same state | 1 | 0 | pass |
| replay | reopening the database gives the same state | 1 | 0 | pass |
| retention | no recall includes expired content | 56 | 0 | pass |
| retention | after a sweep nothing expired is visible | 1 | 0 | pass |
| retention | content that has not expired survives a sweep | 8 | 0 | pass |
| retention | a second sweep writes nothing | 1 | 0 | pass |
| deletion | deleted content is not visible | 64 | 0 | pass |
| deletion | search cannot find deleted content | 64 | 0 | pass |
| deletion | no later recall includes it | 64 | 0 | pass |
| deletion | the log names when and why it was removed | 64 | 0 | pass |
| deletion | the original stays in the log (a tombstone, not erasure) | 64 | 0 | pass |
| deletion | deleted content never reaches the model's context | 64 | 0 | pass |

## Performance

| events | operation | samples | p50_ms | p95_ms | threshold_ms | passed |
|---|---|---|---|---|---|---|
| 1000 | append | 880 | 0.92 | 0.99 | 50 | pass |
| 1000 | replay | 20 | 15.84 | 19.43 | 500 | pass |
| 1000 | recall | 20 | 21.83 | 25.27 | 750 | pass |
| 1000 | query | 20 | 0.11 | 0.13 | 500 | pass |
| 1000 | open | 5 | 3.45 | 6.73 | 10000 | pass |
| 10000 | append | 8800 | 0.94 | 1.05 | 50 | pass |
| 10000 | replay | 20 | 173.83 | 178.7 | 2000 | pass |
| 10000 | recall | 20 | 219.78 | 226.22 | 2500 | pass |
| 10000 | query | 20 | 0.15 | 10.89 | 500 | pass |
| 10000 | open | 5 | 3.25 | 4.25 | 10000 | pass |
