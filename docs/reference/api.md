# API Reference

Everything below is exported from the top-level package:

```python
from audit_ready_memory import Memory, Message, Document, Context, ContextItem, Deletion
```

## `Memory`

An append-only log persisted in an embedded ArcadeDB database.

```python
Memory(path: str | Path)
```

Opens the database at `path`, creating it and its schema if absent. Use it as a context
manager, or call `close()` yourself.

### Writing

| Method | Returns | Notes |
|---|---|---|
| `add_message(message)` | the stored `Message` | Returns a copy with `seq` assigned |
| `add_document(document)` | the stored `Document` | Same |
| `record_context(context)` | the stored `Context` | Every item id must be an existing message or document |
| `delete(targets, reason, *, requested_by=None, session_id=None)` | the stored `Deletion` | `targets` must all be existing messages or documents |

| `expire(*, as_of=None, requested_by=None, session_id=None)` | a `Deletion` or `None` | Deletes everything past its `retain_until`. `as_of` may not be in the future |

Passing an event that already has a `seq` raises `ValueError`. An event belongs to the log
once, and cannot be re-appended.

### Reading

```python
recall(query, *, limit=5, token_budget=8000, session_id=None, source="unknown", actor=None)
    -> tuple[Context, list[Message | Document]]
```

Searches visible, unexpired memory and appends a `Context` naming exactly what it returned,
with the method `keyword_overlap`, each item's rank, score, reason, and estimated tokens, and
the budget. An item that would take the total over `token_budget` is left out. Prefer this
over calling `search()` and `record_context()` separately: it is the reason the audit record
cannot drift from what was actually retrieved.

```python
get(event_id) -> Message | Document | Context | Deletion | None
```

Fetches one event by id, deleted or not. Returns `None` if unknown.

```python
events(*, kind=None, session_id=None, after_seq=None, up_to_seq=None) -> list[event]
```

The log in ascending `seq` order. `kind` takes the literal discriminator: `"message"`,
`"document"`, `"context"`, `"deletion"`.

```python
replay(*, up_to_seq=None) -> MemoryState
```

Folds the log into a state. With `up_to_seq`, the state as it stood after that event. No model is called.

```python
query(cypher, parameters=None) -> list[dict]
```

Read-only Cypher over the [memory graph](../guide/memory-model.md#the-graph). A writing query
raises an error. Returns deleted and expired content too.

```python
len(memory) -> int
```

Total events in the log, including deleted content and tombstones.

## `MemoryState`

A frozen snapshot produced by `replay()`.

| Attribute | Type | |
|---|---|---|
| `messages` | `tuple[Message, ...]` | All, in log order |
| `documents` | `tuple[Document, ...]` | All, in log order |
| `visible_messages` | `tuple[Message, ...]` | Property. Excludes deleted |
| `visible_documents` | `tuple[Document, ...]` | Property. Excludes deleted |
| `deleted` | `Mapping[UUID, Deletion]` | Deleted id to the first tombstone that removed it |
| `contexts` | `tuple[Context, ...]` | Every context, in log order |
| `recall_stats` | `Mapping[UUID, RecallStats]` | Live items only. Derived from `Context` events |
| `last_seq` | `int \| None` | The log position this state reflects |

`is_deleted(event_id) -> bool` is the readable form of `event_id in state.deleted`.

`expired(as_of)` returns the visible messages and documents whose `retain_until` is at or before
`as_of`, in log order. `as_of` must carry a timezone.

`context_entries(context) -> tuple[ContextEntry, ...]` lists the items of a context in rank
order. A `ContextEntry` has `item` (a `ContextItem`), `deleted_by` (the `Deletion` that removed
it, or `None`), and `deleted`. It holds ids, never content.

`RecallStats` has `time_added: datetime`, `num_recalled: int`, and `last_accessed: datetime | None`.
They are computed by replay and never stored.

## `replay`

```python
replay(events: Iterable[event], *, up_to_seq=None) -> MemoryState
```

The fold itself, usable on any ordered sequence of events, not only one from a store. Every
event needs a `seq`, and they must strictly increase; otherwise `ValueError`. That strictness
is deliberate: silently replaying a shuffled log would produce a state nobody can trust. With
`up_to_seq`, events after that position are ignored.

## `search`

```python
search(state: MemoryState, query: str, *, limit=5, as_of=None) -> list[Message | Document]
```

Lowercase word-overlap between the query and each visible message or document, ranked by
overlap count then log order. Deterministic, and blind to deleted content. An empty or
punctuation-only query returns nothing. With `as_of`, content expired by then is left out.

`search_scored()` takes the same arguments and returns `Hit` objects: the `item`, its `score`
(the number of query words it contains), and the words it `matched`.

## `estimate_tokens`

```python
estimate_tokens(text: str) -> int
```

One token for every four characters, rounded up. It is an estimate and not what a provider
bills. Every token count in a `Context` comes from this one function, so it is the one place
to replace with a real tokenizer.

## Events

All four are frozen. See [memory model](../guide/memory-model.md) for the field tables.

```python
Message(speaker=..., content=..., retain_until=None, ...)
Document(name=..., text=..., media_type="text/plain", sha256=None, retain_until=None, ...)
Context(query=..., token_budget=..., policy=..., policy_version=..., items=(), ...)
Deletion(targets=(...), reason=..., requested_by=None, ...)
```

`items` of a `Context` are `ContextItem(id=..., rank=..., score=None, why=..., tokens=None)`.
The [memory model](../guide/memory-model.md#context) lists the rules they must follow.

Common keyword arguments on all of them: `id`, `timestamp`, `session_id`, `source`, `actor`.
Leave `seq` alone. The store sets it.

### Serialization

```python
event_to_dict(event) -> dict     # JSON-compatible
event_from_dict(data) -> event   # dispatches on "kind"
```

Round-trips through JSON without loss. `Event` is the discriminated union if you need it for
type annotations.

## `Assistant`

An optional convenience wrapper that talks to any OpenAI-compatible endpoint, OpenRouter by
default.

```python
Assistant(
    memory,
    *,
    client=None, api_key=None, base_url=OPENROUTER_BASE_URL,
    model="openai/gpt-4o-mini", system_prompt=DEFAULT_SYSTEM_PROMPT,
    name="assistant", recall_limit=5, recent_turns=10, token_budget=16000,
)
```

Raises `MissingAPIKeyError` if no key is given and `OPENROUTER_API_KEY` is unset. Pass
`client=` to inject your own. That is how the test suite runs without a network.

```python
reply(prompt, *, speaker, session_id=None) -> Reply
```

Logs the incoming message, assembles context from recent turns plus keyword matches, appends
the `Context` **before** calling the model, calls it, then logs the answer. The context names
the method `recent_turns_plus_keyword_overlap`, the `token_budget`, and for each item its rank,
score, reason, and estimated tokens. `Reply` carries `message`, `context`, and `items`.

The ordering matters: the audit record is written before the content leaves the machine, so a
failed call still leaves a truthful record of what was about to be sent.

!!! warning
    The model call is a network call. Memory stays local; the recalled text does not. Point
    `base_url` at a local endpoint such as Ollama if that is unacceptable.
