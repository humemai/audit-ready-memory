# Changelog

All notable changes to this project. Versions are the tags of this repository.

## Unreleased

### Breaking

- The `Recall` event is replaced by `Context`, with kind `"context"` and node type `Context`. There is no
  alias. It has `query`, a required `token_budget` above 0, `policy`, `policy_version`, and `items`
  instead of `recalled`. Each item has `id`, `rank` (from 1, no gaps), `score`, `why`, and `tokens`.
  Ranks, unique ids, and the budget are checked when the event is created.
- `Memory.record_recall()` is now `Memory.record_context()`. `Reply.recall` and `Reply.recalled` are now
  `Reply.context` and `Reply.items`. `memory.events(kind="recall")` is now `kind="context"`.
- The `RECALLED` edge is replaced by `INCLUDED`, with `rank`, `score`, and `why` on the edge.
- `RecallStats.last_recalled_at` is now `last_accessed`, and `time_added` is new. `recall_stats` now has
  an entry for every live item, including one that was never used, and no entry for a deleted item.
  Before, a deleted item kept its count.
- `Memory.recall()` takes a `token_budget` (default 8000) and leaves out an item that would go over it.
- A database written by 0.1.0 or earlier raises `ValueError` when opened. There is no migration: record
  its content again in a new database.
- In the benchmark set, the `RECALLED` edge check is now `INCLUDED`, and the documented digests from the
  150th operation on changed, because deleted items no longer count as read. The input did not change.

### Added

- A context records which method chose the items (`keyword_overlap`, or `recent_turns_plus_keyword_overlap`
  for the assistant), its version, the token budget, and each item's rank, score, reason, and estimated
  tokens. The estimate is one token per four characters, in one function, `estimate_tokens()`.
- `replay()` returns every context with its exact items, and `state.context_entries()` marks an item that
  was deleted later and names the deletion, without returning its content. `replay()` also takes
  `up_to_seq`.
- Usage numbers (`time_added`, `last_accessed`, `num_recalled`) are computed by replay and never stored.
- `Session` and `Actor` nodes, with `IN_SESSION` and `SPOKEN_BY` edges from a message. Messages have a
  `turn`, their position in the session.
- Two documented Cypher queries: every context that used an item, including after it was deleted, and
  every item a context used, in rank order.
- The demo's audit log shows, for each AI call, the method, the budget, and the ranked items with score
  and reason. An item deleted since stays listed, marked as deleted, without its text.

### Documentation

- The README uses `main` and shows a `Context` event. The 0.1.0 installation example pins the
  release and shows a `Recall` event. Each uses a separate database directory and demo volume.

## 0.1.0, 4 December 2026

### Breaking

- The memory is stored as a graph. A database written by 0.0.2 or earlier raises `ValueError` when
  opened. There is no migration: such a database must be rebuilt, by recording its content again
  in a new database.
- Requires the `arcadedb` package and Python 3.11 or newer, where 0.0.2 used `arcadedb-embedded`.
- No longer published to PyPI. The demo app ships as a Docker image,
  `ghcr.io/humemai/audit-ready-memory`, and the library is added from a release tag of this
  repository with `uv add git+https://github.com/humemai/audit-ready-memory --tag 0.1.0`.

### Added

- `retain_until` is enforced: recalls and the assistant skip expired content, and
  `Memory.expire()` records the removal.
- `Memory.query()` runs read-only Cypher over the memory graph, with `NEXT`, `RECALLED`, and
  `DELETED` edges.
- A benchmark set with a documented input and output: `python -m benchmarks.run`.
- Timings of the benchmark set on one host against the limits registered before measuring, with the
  raw files and `python -m benchmarks.summarize` to rebuild the table.
- The demo can be hosted with sign-in, one memory per account, and limits. It gained example data,
  keep times, and a view of why an item was read or removed.
- The demo shows the HumemAI logo, linking to humem.ai.
- The demo image runs for one person on their own machine, without sign-in, with
  `ARM_DEMO_LOCAL=1`. Without it, it still refuses to start unless sign-in is configured.
- A hosting guide, with the public demo at memory.humem.ai as the worked example.
- Walkthroughs, templates, and guides on privacy, adoption, and reuse.

### Fixed

- Deleting an item a second time no longer changes which deletion is reported as having removed it.
- The demo closes its databases when it is stopped, so a restart no longer leaves them unclosed.

## 0.0.2, 14 August 2026

- First release with the library: the append-only event log, deterministic replay, tombstone
  deletion, keyword retrieval, the optional assistant, and the local demo.

## 0.0.1, 4 June 2026

- Placeholder package. It contained no implementation.
