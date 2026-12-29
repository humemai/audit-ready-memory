# audit-ready-memory

Audit-ready, local-first memory for AI agents: a time-stamped log you can read, replay, and
delete from, instead of hidden state inside a model or a hosted service.

Memory is stored as an append-only sequence of events in an embedded
[ArcadeDB](https://arcadedb.com/) database. Nothing is ever updated in place. Reads are
recorded as well as writes, so you can answer "what did the model actually see, and when?"
Deletion is an appended tombstone with a required reason, and deleted content can never
re-enter a model's context.

Funded by [SIDN Fund](https://www.sidnfonds.nl/).

## Quickstart

This README follows `main`, where `memory.recall("pump")` records a `Context` event.
For the released `Recall` format, follow the [0.1.0 installation example](docs/getting-started/installation.md#in-your-own-code).

**Use a new database directory and Docker volume for `main`.** Opening a database written
by 0.1.0 or earlier raises `ValueError`. Keep using its original version to read it.

Run the demo app with Docker:

```bash
docker run --pull always -p 127.0.0.1:8501:8501 -e ARM_DEMO_LOCAL=1 -v arm-data-main:/data ghcr.io/humemai/audit-ready-memory:main
```

Then open <http://localhost:8501>. `ARM_DEMO_LOCAL=1` runs it for one person without sign-in,
so the port is bound to `127.0.0.1`: only your own machine can reach it. The memory is kept in
the `arm-data-main` volume. Add `-e OPENROUTER_API_KEY` to pass your OpenRouter key from your shell
and turn the AI assistant on.

## Use it in your own code

The library is no longer published to PyPI. The project there is archived and holds only
0.0.2, which uses an older database format. Add it from this repository instead:

```bash
uv add git+https://github.com/humemai/audit-ready-memory --branch main
```

Python 3.11 or newer. The database is embedded, so there is no server to run.

## Thirty-second example

```python
from audit_ready_memory import Memory, Message, Document

with Memory("./memory-db-main") as memory:
    memory.add_message(Message(speaker="anna", content="the water pump failed on tuesday"))
    memory.add_document(Document(name="repairs.txt", text="pump replaced on wednesday"))

    # Search, and record the search in the same step.
    context, hits = memory.recall("pump")
    for hit in hits:
        print(hit.seq, hit.kind)

    # The read is now in the log too.
    print(len(memory), "events")
    print(memory.events()[-1].kind)  # context
```

Every event carries an `id`, a UTC `timestamp`, and a `seq` assigned by the store. `seq`
gives the log a total order that does not depend on the clock.

## What you get

| Capability | How |
|---|---|
| Read the whole history | `memory.events()`, filterable by kind, session, or `seq` range |
| Rebuild any past state | `memory.replay(up_to_seq=n)`, a pure fold over the log |
| See what the model saw | every AI call appends a `Context` event: the exact items, in order, with score and reason, the method, and the token budget |
| Delete with a reason | `memory.delete(ids, reason="...")` appends a tombstone |
| Retention | set `retain_until`; recalls skip expired content and `memory.expire()` records it |
| Ask why | `memory.query()` runs read-only Cypher, for example every context that used an item |
| Run it anywhere | embedded database, no server, no network |

## Four kinds of event

- **`Message`** is one conversational turn. Who said what.
- **`Document`** is data someone uploaded, stored as extracted text.
- **`Context`** is one AI call. It names which stored items entered the model's context, in what
  order, chosen by which method and version, under which token budget, and for each item its
  score and reason.
- **`Deletion`** is a tombstone naming its targets and why they were removed.

Read the [memory model](https://docs.humem.ai/audit-ready-memory/latest/guide/memory-model/)
for the invariants these guarantee.

## Demo

A Streamlit app showing a small group chatting with each other and an AI, sharing documents,
on top of an audit-ready memory. Run it with Docker as in the [quickstart](#quickstart), or from
a clone:

```bash
uv run --extra demo streamlit run demo/app.py
```

Without an `OPENROUTER_API_KEY` the app still runs. Browsing, the audit log, replay, and
deletion all work. Only the AI chat is disabled. It includes two made-up examples to load. The
same image can be [hosted on a server with Google sign-in](https://docs.humem.ai/audit-ready-memory/latest/guide/hosting/),
as the public demo at <https://memory.humem.ai> is.

## Honest limits

- **Deletion is a tombstone, not erasure.** Deleted content stays in the append-only log and
  is excluded from every read. If you need the bytes gone from disk, this is not that.
- **Expiry is recorded only when you ask.** Recalls skip content past its `retain_until`, but
  the deletion is written when you call `memory.expire()`. Nothing schedules that call.
- **Retrieval is keyword overlap.** Deliberately simple and deterministic. No embeddings.
- **The demo's model call is a cloud call.** The memory is local; recalled text sent to
  OpenRouter is not.

More in [limitations](https://docs.humem.ai/audit-ready-memory/latest/guide/limitations/).

## Benchmarks

```bash
uv run python -m benchmarks.run
```

Checks consistency, replay, retention, and deletion on a documented input with a documented
output, and can time the everyday operations. See
[benchmarks](https://docs.humem.ai/audit-ready-memory/latest/guide/benchmarks/). A timed run on one
host, with its raw files and the table generated from them, is in
[`benchmarks/results/2026-11-27-mini/`](benchmarks/results/2026-11-27-mini/summary.md).

## Documentation

<https://docs.humem.ai/audit-ready-memory/latest/>

In this repository: [in one page](docs/summary.md), [walkthroughs](docs/guide/walkthroughs.md),
[privacy and data flow](docs/guide/privacy-and-data-flow.md),
[adoption guide](docs/guide/adoption.md), [templates](docs/guide/templates.md), and
[questions](docs/guide/faq.md). [Feedback](https://github.com/humemai/audit-ready-memory/issues/new?template=feedback.yml)
is welcome, no technical knowledge needed.

## Development

```bash
bash scripts/verify.sh   # set up, tests, benchmark set, examples
```

See [contributing](CONTRIBUTING.md) and the [changelog](CHANGELOG.md).

## License

MIT. See [LICENSE](LICENSE).
