"""Deterministic replay: reconstruct memory state from the event log.

``replay`` is a pure fold over the ordered log. Given the same events it
always produces the same :class:`MemoryState`, which is what makes the
log auditable: any past state can be reproduced exactly, and deletion is
visible as a tombstone rather than silent absence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Mapping
from uuid import UUID

from .events import Context, ContextItem, Deletion, Document, Message

ConcreteEvent = Message | Document | Context | Deletion


@dataclass(frozen=True)
class RecallStats:
    """Usage numbers of a live item, computed from the log, never stored.

    ``time_added`` is the item's own timestamp. ``num_recalled`` counts the
    contexts that included it, and ``last_accessed`` is the timestamp of the
    latest of them (``None`` if there is none).
    """

    time_added: datetime
    num_recalled: int = 0
    last_accessed: datetime | None = None


@dataclass(frozen=True)
class ContextEntry:
    """One item of a context, joined with what the log says about it now.

    It holds no content, only the id. ``deleted_by`` is the first tombstone
    for the item in this state, or ``None`` if the item is still live.
    """

    item: ContextItem
    deleted_by: Deletion | None = None

    @property
    def deleted(self) -> bool:
        return self.deleted_by is not None


@dataclass(frozen=True)
class MemoryState:
    """Memory state at a point in the log (after event ``last_seq``)."""

    messages: tuple[Message, ...] = ()
    documents: tuple[Document, ...] = ()
    deleted: Mapping[UUID, Deletion] = field(default_factory=dict)
    contexts: tuple[Context, ...] = ()
    # live items only: a deleted item has no entry
    recall_stats: Mapping[UUID, RecallStats] = field(default_factory=dict)
    last_seq: int | None = None

    @property
    def visible_messages(self) -> tuple[Message, ...]:
        """Messages in log order, excluding deleted ones."""
        return tuple(m for m in self.messages if m.id not in self.deleted)

    @property
    def visible_documents(self) -> tuple[Document, ...]:
        """Documents in log order, excluding deleted ones."""
        return tuple(d for d in self.documents if d.id not in self.deleted)

    def is_deleted(self, event_id: UUID) -> bool:
        return event_id in self.deleted

    def context_entries(self, context: Context) -> tuple[ContextEntry, ...]:
        """The items of a context in rank order, marked deleted where they are.

        The context stays whole after a deletion; only the mark changes. No
        content is returned, so the result is safe to show next to a model's
        input but is not a source of content for one.
        """
        return tuple(
            ContextEntry(item, self.deleted.get(item.id)) for item in context.items
        )

    def expired(self, as_of: datetime) -> tuple[Message | Document, ...]:
        """Visible content whose ``retain_until`` is at or before ``as_of``.

        In log order. The time is an argument, never read from the clock, so
        the state stays a function of the log alone. ``as_of`` must carry a
        timezone.
        """
        if as_of.utcoffset() is None:
            raise ValueError("as_of must be timezone-aware")
        due = [
            item
            for item in (*self.visible_messages, *self.visible_documents)
            if item.retain_until is not None and item.retain_until <= as_of
        ]
        return tuple(sorted(due, key=lambda item: item.seq))


def replay(
    events: Iterable[ConcreteEvent], *, up_to_seq: int | None = None
) -> MemoryState:
    """Fold an ordered event log into a :class:`MemoryState`.

    Events must be in log order with ``seq`` assigned and strictly
    increasing; raises ``ValueError`` otherwise. With ``up_to_seq``, events
    after that position are ignored, which gives the state as of that event.
    """
    messages: list[Message] = []
    documents: list[Document] = []
    contexts: list[Context] = []
    deleted: dict[UUID, Deletion] = {}
    used: dict[UUID, tuple[int, datetime]] = {}
    last_seq: int | None = None

    for event in events:
        if event.seq is None:
            raise ValueError(f"event {event.id} has no seq; not from the log")
        if last_seq is not None and event.seq <= last_seq:
            raise ValueError(
                f"out-of-order event: seq {event.seq} after seq {last_seq}"
            )
        if up_to_seq is not None and event.seq > up_to_seq:
            break
        last_seq = event.seq

        if isinstance(event, Message):
            messages.append(event)
        elif isinstance(event, Document):
            documents.append(event)
        elif isinstance(event, Context):
            contexts.append(event)
            for item in event.items:
                count, _ = used.get(item.id, (0, event.timestamp))
                used[item.id] = (count + 1, event.timestamp)
        elif isinstance(event, Deletion):
            for target in event.targets:
                # The first deletion is the one that removed the item; a later
                # one stays in the log but changes nothing.
                deleted.setdefault(target, event)

    recall_stats = {}
    for item in (*messages, *documents):
        if item.id in deleted:
            continue
        count, last = used.get(item.id, (0, None))
        recall_stats[item.id] = RecallStats(item.timestamp, count, last)

    return MemoryState(
        messages=tuple(messages),
        documents=tuple(documents),
        deleted=deleted,
        contexts=tuple(contexts),
        recall_stats=recall_stats,
        last_seq=last_seq,
    )
