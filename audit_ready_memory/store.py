"""ArcadeDB-backed append-only memory.

``Memory`` persists events from :mod:`audit_ready_memory.events` into an
embedded ArcadeDB database. Appends are the only write path: events are
never updated or removed. Deletion of memory content happens by appending
a ``Deletion`` event; the log itself stays intact.

Each appended event gets a monotonically increasing ``seq`` assigned by
the store, giving the log a total order independent of wall-clock time.

The log is stored as a graph. Every event is a node, labelled ``Message``,
``Document``, ``Context``, or ``Deletion``. ``NEXT`` links consecutive messages
of a session, ``INCLUDED`` links a context to each item it used (with the
item's rank, score, and reason), and ``DELETED`` links a deletion to what it
removed. Two more node types are created when first seen: ``Session`` (reached
by ``IN_SESSION`` from a message) and ``Actor`` (reached by ``SPOKEN_BY``).
The edges are written in the same transaction as their event. Replay reads
only the events and their ``seq``, so every node and edge can be rebuilt from
the log.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

import arcadedb

from .events import (
    Context,
    ContextItem,
    Deletion,
    Document,
    Message,
    event_from_dict,
    event_to_dict,
)
from .replay import MemoryState, replay
from .retrieval import POLICY, POLICY_VERSION, render_item, search_scored
from .tokens import estimate_tokens

_EVENT_TYPE = "MemoryEvent"
_NODE_TYPES = {
    "message": "Message",
    "document": "Document",
    "context": "Context",
    "deletion": "Deletion",
}
# not events: created when first seen, keyed by the named property
_ENTITY_KEYS = {"Session": "id", "Actor": "name"}
_EDGE_TYPES = ("NEXT", "INCLUDED", "DELETED", "IN_SESSION", "SPOKEN_BY")

DEFAULT_TOKEN_BUDGET = 8000

ConcreteEvent = Message | Document | Context | Deletion


class Memory:
    """Append-only memory log persisted in an embedded ArcadeDB database.

    Usage::

        with Memory("./memory-db") as memory:
            m = memory.add_message(Message(speaker="anna", content="hi"))
            d = memory.add_document(Document(name="report.txt", text="..."))
            memory.record_context(
                Context(
                    query="report",
                    token_budget=1000,
                    policy="by_hand",
                    policy_version="1",
                    items=(ContextItem(id=d.id, rank=1, why="chosen by hand"),),
                )
            )
            memory.delete((m.id,), reason="user request")
    """

    def __init__(self, path: str | Path):
        path = str(path)
        if arcadedb.database_exists(path):
            self._db = arcadedb.open_database(path)
            self._require_graph_layout(path)
        else:
            self._db = arcadedb.create_database(path)
            self._init_schema()
        self._next_seq = self._max_seq() + 1
        # last message id and turn per session, filled in as sessions are written to
        self._tail: dict[str | None, tuple[str | None, int]] = {}
        # Session and Actor nodes known to exist
        self._known: set[tuple[str, str]] = set()

    def _require_graph_layout(self, path: str) -> None:
        rows = self._db.query(
            "sql", "SELECT type FROM schema:types WHERE name = ?", _EVENT_TYPE
        ).to_list()
        has_sessions = self._db.query(
            "sql", "SELECT FROM schema:types WHERE name = 'Session'"
        ).to_list()
        if not rows or rows[0]["type"] != "vertex" or not has_sessions:
            self._db.close()
            raise ValueError(
                f"{path} does not use the current graph layout; databases written "
                "by audit-ready-memory 0.1.0 or earlier use an older layout and "
                "must be rebuilt by recording their content again in a new database"
            )

    def _init_schema(self) -> None:
        cmds = [
            f"CREATE VERTEX TYPE {_EVENT_TYPE}",
            f"CREATE PROPERTY {_EVENT_TYPE}.id STRING",
            f"CREATE PROPERTY {_EVENT_TYPE}.seq LONG",
            f"CREATE PROPERTY {_EVENT_TYPE}.kind STRING",
            f"CREATE PROPERTY {_EVENT_TYPE}.timestamp STRING",
            f"CREATE PROPERTY {_EVENT_TYPE}.session_id STRING",
            f"CREATE PROPERTY {_EVENT_TYPE}.turn LONG",
            f"CREATE PROPERTY {_EVENT_TYPE}.payload STRING",
            f"CREATE INDEX ON {_EVENT_TYPE} (id) UNIQUE",
            f"CREATE INDEX ON {_EVENT_TYPE} (seq) UNIQUE",
            *(
                f"CREATE VERTEX TYPE {name} EXTENDS {_EVENT_TYPE}"
                for name in _NODE_TYPES.values()
            ),
            *(
                cmd
                for name, key in _ENTITY_KEYS.items()
                for cmd in (
                    f"CREATE VERTEX TYPE {name}",
                    f"CREATE PROPERTY {name}.{key} STRING",
                    f"CREATE INDEX ON {name} ({key}) UNIQUE",
                )
            ),
            *(f"CREATE EDGE TYPE {name}" for name in _EDGE_TYPES),
        ]
        for cmd in cmds:
            self._db.command("sql", cmd)

    def _max_seq(self) -> int:
        result = self._db.query(
            "sql", f"SELECT max(seq) AS max_seq FROM {_EVENT_TYPE}"
        ).to_list()
        if not result or result[0].get("max_seq") is None:
            return -1
        return int(result[0]["max_seq"])

    def _append(self, event: ConcreteEvent) -> ConcreteEvent:
        if event.seq is not None:
            raise ValueError(f"event {event.id} already has seq={event.seq}")
        update: dict[str, object] = {"seq": self._next_seq}
        previous = None
        if isinstance(event, Message):
            if event.turn is not None:
                raise ValueError(f"message {event.id} already has turn={event.turn}")
            previous, last_turn = self._session_tail(event.session_id)
            update["turn"] = last_turn + 1
        stored = event.model_copy(update=update)
        data = event_to_dict(stored)
        fields = "id = ?, seq = ?, kind = ?, timestamp = ?, session_id = ?, payload = ?"
        values = [
            data["id"],
            stored.seq,
            data["kind"],
            data["timestamp"],
            data["session_id"],
            json.dumps(data),
        ]
        if isinstance(stored, Message):
            fields += ", turn = ?"
            values.append(stored.turn)
        created: list[tuple[str, str]] = []
        with self._db.transaction():
            self._db.command(
                "sql",
                f"INSERT INTO {_NODE_TYPES[stored.kind]} SET {fields}",
                *values,
            )
            if previous is not None:
                self._link("NEXT", previous, data["id"])
            if isinstance(stored, Message):
                if stored.session_id is not None:
                    created += self._ensure("Session", stored.session_id)
                    self._link_entity(
                        "IN_SESSION", data["id"], "Session", stored.session_id
                    )
                created += self._ensure("Actor", stored.speaker)
                self._link_entity("SPOKEN_BY", data["id"], "Actor", stored.speaker)
            elif isinstance(stored, Context):
                for item in stored.items:
                    self._link(
                        "INCLUDED",
                        data["id"],
                        str(item.id),
                        rank=item.rank,
                        score=item.score,
                        why=item.why,
                    )
            elif isinstance(stored, Deletion):
                for target in dict.fromkeys(stored.targets):
                    self._link("DELETED", data["id"], str(target))
        self._next_seq += 1
        self._known.update(created)
        if isinstance(stored, Message):
            self._tail[stored.session_id] = (data["id"], stored.turn)
        return stored

    def _session_tail(self, session_id: str | None) -> tuple[str | None, int]:
        """The last message id and its turn in a session (``(None, 0)`` if empty)."""
        if session_id not in self._tail:
            clause = "session_id IS NULL" if session_id is None else "session_id = ?"
            params = () if session_id is None else (session_id,)
            rows = self._db.query(
                "sql",
                f"SELECT id, turn FROM Message WHERE {clause} "
                "ORDER BY seq DESC LIMIT 1",
                *params,
            ).to_list()
            self._tail[session_id] = (
                (rows[0]["id"], int(rows[0]["turn"])) if rows else (None, 0)
            )
        return self._tail[session_id]

    def _ensure(self, node_type: str, value: str) -> list[tuple[str, str]]:
        """Create a Session or Actor node if it does not exist yet.

        Returns what was created, so the caller can cache it once the
        transaction has committed.
        """
        key = _ENTITY_KEYS[node_type]
        if (node_type, value) in self._known:
            return []
        rows = self._db.query(
            "sql", f"SELECT FROM {node_type} WHERE {key} = ?", value
        ).to_list()
        if rows:
            self._known.add((node_type, value))
            return []
        self._db.command("sql", f"INSERT INTO {node_type} SET {key} = ?", value)
        return [(node_type, value)]

    def _link_entity(self, edge: str, source: str, node_type: str, value: str) -> None:
        key = _ENTITY_KEYS[node_type]
        self._db.command(
            "sql",
            f"CREATE EDGE {edge} "
            f"FROM (SELECT FROM {_EVENT_TYPE} WHERE id = ?) "
            f"TO (SELECT FROM {node_type} WHERE {key} = ?)",
            source,
            value,
        )

    def _link(self, edge: str, source: str, target: str, **properties) -> None:
        """Link two events. ``None`` properties are left off the edge."""
        given = {name: value for name, value in properties.items() if value is not None}
        assign = ", ".join(f"{name} = ?" for name in given)
        self._db.command(
            "sql",
            f"CREATE EDGE {edge} "
            f"FROM (SELECT FROM {_EVENT_TYPE} WHERE id = ?) "
            f"TO (SELECT FROM {_EVENT_TYPE} WHERE id = ?)"
            + (f" SET {assign}" if assign else ""),
            source,
            target,
            *given.values(),
        )

    def _require_content_event(self, event_id: UUID, action: str) -> None:
        existing = self.get(event_id)
        if existing is None:
            raise ValueError(f"cannot {action} unknown event {event_id}")
        if not isinstance(existing, (Message, Document)):
            raise ValueError(
                f"cannot {action} {existing.kind} event {event_id}; "
                "only messages and documents hold memory content"
            )

    def add_message(self, message: Message) -> Message:
        """Append a conversational turn (episodic memory)."""
        return self._append(message)

    def add_document(self, document: Document) -> Document:
        """Append an uploaded document (semantic memory)."""
        return self._append(document)

    def record_context(self, context: Context) -> Context:
        """Append one AI call: which memories entered its context, and why.

        Each item must reference an existing message or document.
        """
        for item in context.items:
            self._require_content_event(item.id, "include")
        return self._append(context)

    def recall(
        self,
        query: str,
        *,
        limit: int = 5,
        token_budget: int = DEFAULT_TOKEN_BUDGET,
        session_id: str | None = None,
        source: str = "unknown",
        actor: str | None = None,
    ) -> tuple[Context, list[Message | Document]]:
        """Search visible memory and append a matching ``Context`` event.

        The method is ``keyword_overlap``: items are ranked by how many query
        words they contain, then by log order. Items are added in that order
        while their estimated tokens (see :mod:`audit_ready_memory.tokens`) fit
        in ``token_budget``; an item that does not fit is left out and the next
        one is tried. The returned items are exactly the ones recorded in the
        audit log; retrieval and its audit record cannot diverge. Content whose
        ``retain_until`` has passed at the time of the call is left out,
        whether or not :meth:`expire` has run.
        """
        now = datetime.now(timezone.utc)
        found = search_scored(self.replay(), query, limit=limit, as_of=now)
        items: list[ContextItem] = []
        chosen: list[Message | Document] = []
        used = 0
        for found_item in found:
            tokens = estimate_tokens(render_item(found_item.item))
            if used + tokens > token_budget:
                continue
            used += tokens
            chosen.append(found_item.item)
            items.append(
                ContextItem(
                    id=found_item.item.id,
                    rank=len(items) + 1,
                    score=float(found_item.score),
                    why=found_item.why,
                    tokens=tokens,
                )
            )
        context = self.record_context(
            Context(
                timestamp=now,
                query=query,
                token_budget=token_budget,
                policy=POLICY,
                policy_version=POLICY_VERSION,
                items=tuple(items),
                session_id=session_id,
                source=source,
                actor=actor,
            )
        )
        return context, chosen

    def delete(
        self,
        targets: tuple[UUID, ...] | list[UUID],
        reason: str,
        *,
        requested_by: str | None = None,
        session_id: str | None = None,
    ) -> Deletion:
        """Append a ``Deletion`` event after validating its targets.

        Each target must be an existing message or document. The targets'
        content stays in the log (the log is append-only) but is excluded
        from replayed memory state from this point on.
        """
        for target in targets:
            self._require_content_event(target, "delete")
        event = Deletion(
            targets=tuple(targets),
            reason=reason,
            requested_by=requested_by,
            session_id=session_id,
        )
        return self._append(event)

    def expire(
        self,
        *,
        as_of: datetime | None = None,
        requested_by: str | None = None,
        session_id: str | None = None,
    ) -> Deletion | None:
        """Delete everything whose retention has run out, as one ``Deletion``.

        ``as_of`` defaults to now. It must carry a timezone and may not be in
        the future, because a deletion cannot be undone. Returns ``None``, and
        writes nothing, if nothing has expired.
        """
        now = datetime.now(timezone.utc)
        as_of = as_of or now
        expired = self.replay().expired(as_of)
        if as_of > now:
            raise ValueError(f"as_of {as_of.isoformat()} is in the future")
        if not expired:
            return None
        return self.delete(
            tuple(item.id for item in expired),
            reason=f"retention period elapsed (as of {as_of.isoformat()})",
            requested_by=requested_by,
            session_id=session_id,
        )

    def get(self, event_id: UUID | str) -> ConcreteEvent | None:
        """Return the event with the given id, or ``None`` if absent."""
        rows = self._db.query(
            "sql",
            f"SELECT payload FROM {_EVENT_TYPE} WHERE id = ?",
            str(event_id),
        ).to_list()
        if not rows:
            return None
        return event_from_dict(json.loads(rows[0]["payload"]))

    def events(
        self,
        *,
        kind: str | None = None,
        session_id: str | None = None,
        after_seq: int | None = None,
        up_to_seq: int | None = None,
    ) -> list[ConcreteEvent]:
        """Return events in log order (ascending ``seq``), optionally filtered."""
        clauses = []
        params: list[object] = []
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        if session_id is not None:
            clauses.append("session_id = ?")
            params.append(session_id)
        if after_seq is not None:
            clauses.append("seq > ?")
            params.append(after_seq)
        if up_to_seq is not None:
            clauses.append("seq <= ?")
            params.append(up_to_seq)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._db.query(
            "sql",
            f"SELECT payload FROM {_EVENT_TYPE}{where} ORDER BY seq ASC",
            *params,
        ).to_list()
        return [event_from_dict(json.loads(row["payload"])) for row in rows]

    def query(self, cypher: str, parameters: dict | None = None) -> list[dict]:
        """Run a read-only Cypher query over the memory graph.

        A query that would write raises an error from the database, so the log
        stays append-only. This is an audit view: it also returns deleted and
        expired content. Do not put its results into a model's context; use
        :meth:`recall` for that.
        """
        args = () if parameters is None else (parameters,)
        return self._db.query("opencypher", cypher, *args).to_list()

    def replay(self, *, up_to_seq: int | None = None) -> MemoryState:
        """Reconstruct memory state from the log, optionally at a past point.

        Nothing here calls a model: contexts and their items come from the log.
        """
        return replay(self.events(up_to_seq=up_to_seq))

    def __len__(self) -> int:
        return self._db.count_type(_EVENT_TYPE)

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> Memory:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
