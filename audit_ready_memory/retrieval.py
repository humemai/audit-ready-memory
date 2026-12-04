"""Naive keyword retrieval over visible memory state.

Deliberately simple: lowercase word overlap between the query and each
visible message/document. Deleted content is never searched, so deleted
items can never be recalled into an AI's context. Ranking is
deterministic: overlap count descending, then log order (``seq``).

The method is named ``keyword_overlap``. Its score is the number of distinct
query words the item contains.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from .events import Document, Message
from .replay import MemoryState

ContentEvent = Message | Document

POLICY = "keyword_overlap"
POLICY_VERSION = "1"

_WORD = re.compile(r"\w+", re.UNICODE)


def _tokens(text: str) -> set[str]:
    return {match.group().lower() for match in _WORD.finditer(text)}


def _searchable_text(event: ContentEvent) -> str:
    if isinstance(event, Message):
        return f"{event.speaker} {event.content}"
    return f"{event.name} {event.text}"


@dataclass(frozen=True)
class Hit:
    """A search result: the item, its score, and the query words it matched."""

    item: ContentEvent
    score: int
    matched: tuple[str, ...]

    @property
    def why(self) -> str:
        return "matched query terms: " + ", ".join(self.matched)


def render_item(item: ContentEvent, *, max_chars: int | None = None) -> str:
    """The text an item contributes to a context.

    ``max_chars`` cuts a document's text; a message is never cut.
    """
    if isinstance(item, Message):
        return f"{item.speaker}: {item.content}"
    text = item.text if max_chars is None else item.text[:max_chars]
    return f"[document: {item.name}]\n{text}"


def search_scored(
    state: MemoryState,
    query: str,
    *,
    limit: int = 5,
    as_of: datetime | None = None,
) -> list[Hit]:
    """Return up to ``limit`` visible hits for ``query``, best first.

    With ``as_of``, content whose retention has run out by then is left out.
    Without it, only deletion hides content.
    """
    query_tokens = _tokens(query)
    if not query_tokens:
        return []
    expired = {item.id for item in state.expired(as_of)} if as_of else set()
    scored: list[Hit] = []
    for event in (*state.visible_messages, *state.visible_documents):
        if event.id in expired:
            continue
        matched = tuple(sorted(query_tokens & _tokens(_searchable_text(event))))
        if matched:
            scored.append(Hit(event, len(matched), matched))
    scored.sort(key=lambda hit: (-hit.score, hit.item.seq))
    return scored[:limit]


def search(
    state: MemoryState,
    query: str,
    *,
    limit: int = 5,
    as_of: datetime | None = None,
) -> list[ContentEvent]:
    """Like :func:`search_scored`, but only the items."""
    return [hit.item for hit in search_scored(state, query, limit=limit, as_of=as_of)]
