# Memory Model

Memory is a sequence of immutable, time-stamped events. There is no mutable "current state"
stored anywhere. State is derived by folding the log. That single choice is what makes the
history auditable: any past state can be rebuilt exactly, and a deletion is visible as an
act rather than as an absence.

## Fields every event carries

| Field | Type | Meaning |
|---|---|---|
| `id` | `UUID` | Stable identity, generated on creation |
| `timestamp` | aware `datetime` | When it happened. Always normalized to UTC |
| `seq` | `int \| None` | Position in the log. `None` until the store assigns it |
| `session_id` | `str \| None` | Groups events from one conversation or run |
| `source` | `str` | Where it came from, e.g. `"chat"`. Defaults to `"unknown"` |
| `actor` | `str \| None` | Which agent or component produced it |

`timestamp` records when something happened; `seq` records the order it was written. They can
disagree. A backdated import has an old timestamp and a new `seq`. The log's total
order is always `seq`. Replay depends on `seq` alone, so it does not break when clocks do.

Events are frozen Pydantic models. Once created, they cannot be mutated.

## The four kinds

### `Message`

One conversational turn.

| Field | Notes |
|---|---|
| `speaker` | Required, non-empty |
| `content` | Required, non-empty |
| `turn` | Position within its session, counting from 1. The store sets it. Messages without a `session_id` share one count |
| `retain_until` | Optional. Recalls skip the item from this moment. See [retention and deletion](retention-and-deletion.md) |

### `Document`

Data someone brought.

| Field | Notes |
|---|---|
| `name` | Required, non-empty |
| `text` | Required, non-empty. Extracted plain text |
| `media_type` | Defaults to `text/plain` |
| `sha256` | Optional digest of the original bytes |
| `retain_until` | Optional. Same rule as for messages |

Documents hold extracted text, not the original file. The digest is the link back to the
bytes if you keep them elsewhere.

### `Context`

One AI call: which stored items went into its context, in what order, chosen by which named
method, and under which token budget.

| Field | Notes |
|---|---|
| `query` | Required, non-empty |
| `token_budget` | Required whole number above 0. How many tokens the selection could use |
| `policy` | Required. The name of the selection method, for example `keyword_overlap` |
| `policy_version` | Required. The version of that method, so a change in it can be seen |
| `items` | Tuple of entries, in rank order. May be empty |

Each entry of `items`:

| Field | Notes |
|---|---|
| `id` | The message or document that went in |
| `rank` | Position in the context, counting from 1 |
| `score` | The method's score for it, or `None` if the method has none |
| `why` | A short reason, for example `matched query terms: pump` |
| `tokens` | Estimated tokens it used, or `None` if not counted |

These rules are checked when the event is created. Ranks run from 1 to the number of items
without gaps. An id appears once. If every entry states its `tokens`, they add up to at most
`token_budget`. A `Context` that breaks one raises `ValidationError`.

This is the event that makes reads auditable rather than invisible. Most memory systems log
what was written. The question an audit asks is what was *used*, and why that and not
something else. A `Context` answers it without calling the model again.

Tokens are an estimate: one token for every four characters, rounded up
(`estimate_tokens()` in `audit_ready_memory.tokens`). It is not what a model provider bills.
To count with a real tokenizer, replace that one function.

`Memory.recall()` writes a `Context` with the method `keyword_overlap`, version `1`. The
score is the number of query words an item contains. It adds items in rank order while they
fit the budget, and skips one that does not. The assistant writes
`recent_turns_plus_keyword_overlap`: its recent turns, plus keyword matches. A recent turn
that matched nothing has no score. Its rank is its position in the prompt: documents first,
then messages, each in log order. If the items are over the budget, unmatched recent turns go
first, then the weakest matches.

### `Deletion`

A tombstone.

| Field | Notes |
|---|---|
| `targets` | At least one id. Must be existing messages or documents |
| `reason` | Required, non-empty |
| `requested_by` | Optional. Who asked |

## Invariants

These are enforced in code and asserted in the test suite:

1. **Append-only.** The store issues no `UPDATE` and no `DELETE`. Every write adds an event
   and the edges that start or end at it.
2. **`seq` is assigned by the store and strictly increases.** Appending an event that already
   has a `seq` raises `ValueError`.
3. **`seq` survives reopening.** The store resumes from the highest `seq` in the database.
4. **Replay is a pure fold.** Same events in, same `MemoryState` out. Out-of-order or
   unsequenced events raise `ValueError` rather than replaying wrong.
5. **Deletion targets must exist and must be content.** You cannot delete a `Context`, a
   `Deletion`, or an unknown id.
6. **Deleted content is unreachable by reads.** It is excluded from `visible_messages`,
   `visible_documents`, and search, so it cannot re-enter a model's context.
7. **Tombstones do not erase.** The targeted events remain in the log and remain retrievable
   with `get()`.

## The graph

The log is stored as a graph in ArcadeDB.

| Node | One per |
|---|---|
| `Message`, `Document`, `Context`, `Deletion` | event of that kind. All four also match `MemoryEvent` |
| `Session` | `session_id`, created when a message first names it. Property `id` |
| `Actor` | speaker, created when first seen. Property `name` |

| Edge | From | To | Properties |
|---|---|---|---|
| `NEXT` | a message | the next message with the same `session_id` | |
| `INCLUDED` | a `Context` | each message or document it used | `rank`, `score`, `why` |
| `DELETED` | a `Deletion` | each message or document it targeted | |
| `IN_SESSION` | a message | its `Session` | |
| `SPOKEN_BY` | a message | its `Actor` | |

```mermaid
flowchart LR
    c["Context<br/>policy, token_budget"] -- "INCLUDED (rank, score, why)" --> m["Message or Document"]
    d["Deletion<br/>reason"] -- DELETED --> m
    m -- NEXT --> n["next Message"]
    m -- IN_SESSION --> s["Session"]
    m -- SPOKEN_BY --> a["Actor"]
```

Messages without a `session_id` form one chain of their own and have no `Session` node. Follow
`NEXT` backwards for the previous message. Each event and its edges are written in one
transaction. A `Session` or `Actor` node is created in the transaction of the first message
that names it.

Every event node has `id`, `seq`, `kind`, `timestamp`, `session_id`, and `payload` (the whole
event as JSON). Messages also have `turn`.

Everything in the graph is derived from the log, so it can be rebuilt by replay. A message keeps
its `session_id` and `speaker` on the event itself, so replay needs no edges.

### Example queries

Every context that used an item, including after the item was deleted. A deletion hides an
item from reads. It does not remove the context that used it.

```cypher
MATCH (c:Context)-[i:INCLUDED]->(m:MemoryEvent {id: $id})
RETURN c.seq AS context, i.rank AS rank, i.score AS score, i.why AS why
ORDER BY context
```

Every item a context used, in rank order:

```cypher
MATCH (c:Context {id: $id})-[i:INCLUDED]->(m:MemoryEvent)
RETURN i.rank AS rank, m.seq AS item, i.score AS score, i.why AS why
ORDER BY rank
```

Run them with `memory.query(cypher, {"id": str(some_id)})`.

`query()` refuses anything that would write. It is an audit view, so it also returns deleted and
expired content, and its results should not go into a model's context.

Databases written by version 0.1.0 or earlier use an older layout, and opening one raises
`ValueError`. There is no migration: record the content again in a new database.

## Replaying

`replay()` folds the log into a `MemoryState`:

| Attribute | Meaning |
|---|---|
| `messages`, `documents` | Everything ever written, in log order |
| `visible_messages`, `visible_documents` | The same, minus deleted |
| `deleted` | Map of deleted id to the first `Deletion` that removed it. Deleting it again adds to the log but does not change this |
| `contexts` | Every `Context` in the log, in order, with its policy, budget, and exact items |
| `recall_stats` | Per live item: `time_added`, `last_accessed`, and `num_recalled` |
| `last_seq` | The point in the log this state corresponds to |

`state.context_entries(context)` returns the items of a context in rank order. Each entry has
the stored `item` (id, rank, score, why, tokens) and `deleted_by`, the tombstone that removed
the item or `None`. An item deleted after the context stays in the list, marked deleted. The
entry holds the id only, so a deleted item's content is not returned.

Pass `up_to_seq=n` to get the state as it stood after event `n`. That is the mechanism behind
the demo's replay slider, and behind the answer to "what did this system know last Tuesday?"

Nothing here calls a model. A context comes from the log as it was written.

The usage numbers are derived, not stored. `time_added` is the timestamp of the item itself.
`num_recalled` counts the contexts that included it, and `last_accessed` is the timestamp of
the latest of them (`None` if there is none). A deleted item has no entry in `recall_stats`,
so it does not count as live. The contexts that used it stay in `contexts`.

## What determinism does and does not cover

Replay is deterministic over the memory: the same log always yields the same state, and
therefore the same context assembled for a model. It says nothing about what the model then
writes. Language models are not deterministic, and this library does not make them so. The
reproducible part is the input, which is the part an audit can act on.
