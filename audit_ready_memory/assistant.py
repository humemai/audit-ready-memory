"""LLM assistant wired to the audit-ready memory.

The assistant talks to any OpenAI-compatible endpoint (OpenRouter by
default). Every piece of stored memory that enters the model's context is
recorded as a ``Context`` event *before* the model is called, so the audit
log and the actual context cannot diverge. The record names the selection
method (``recent_turns_plus_keyword_overlap``), the token budget, and for
each item its rank, score, reason, and estimated tokens. The API key lives in the
``OPENROUTER_API_KEY`` environment variable; it is never written to the
memory database or the log.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone

from .events import Context, ContextItem, Document, Message
from .retrieval import ContentEvent, render_item, search_scored
from .store import Memory
from .tokens import estimate_tokens

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openai/gpt-4o-mini"
API_KEY_ENV_VAR = "OPENROUTER_API_KEY"

DEFAULT_SYSTEM_PROMPT = (
    "You are a helpful assistant embedded in a small group's shared "
    "workspace. You can see a slice of the group's memory: recent "
    "conversation turns and excerpts of uploaded documents. Everything "
    "you were shown is listed below; you have no other knowledge of the "
    "group. Answer based on that memory, and say so plainly when the "
    "memory does not contain the answer."
)

_MAX_DOCUMENT_CHARS = 4000

POLICY = "recent_turns_plus_keyword_overlap"
POLICY_VERSION = "1"
DEFAULT_TOKEN_BUDGET = 16_000


class MissingAPIKeyError(RuntimeError):
    """Raised when no API key is configured for the LLM endpoint."""


@dataclass(frozen=True)
class Reply:
    """Outcome of one assistant turn, fully recorded in the log."""

    message: Message
    context: Context
    items: tuple[ContentEvent, ...]


def _format_context(items: tuple[ContentEvent, ...]) -> str:
    documents = [item for item in items if isinstance(item, Document)]
    messages = [item for item in items if isinstance(item, Message)]
    parts = []
    if documents:
        blocks = [render_item(doc, max_chars=_MAX_DOCUMENT_CHARS) for doc in documents]
        parts.append("Shared documents:\n\n" + "\n\n".join(blocks))
    if messages:
        lines = [render_item(message) for message in messages]
        parts.append("Conversation:\n\n" + "\n".join(lines))
    if not parts:
        return "The group's memory is empty."
    return "\n\n".join(parts)


class Assistant:
    """One AI group member backed by an audit-ready :class:`Memory`."""

    def __init__(
        self,
        memory: Memory,
        *,
        client=None,
        api_key: str | None = None,
        base_url: str = OPENROUTER_BASE_URL,
        model: str = DEFAULT_MODEL,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        name: str = "assistant",
        recall_limit: int = 5,
        recent_turns: int = 10,
        token_budget: int = DEFAULT_TOKEN_BUDGET,
    ):
        if client is None:
            api_key = api_key or os.environ.get(API_KEY_ENV_VAR)
            if not api_key:
                raise MissingAPIKeyError(
                    f"set {API_KEY_ENV_VAR} or pass api_key= to enable chat"
                )
            from openai import OpenAI

            client = OpenAI(base_url=base_url, api_key=api_key)
        self._memory = memory
        self._client = client
        self.model = model
        self.system_prompt = system_prompt
        self.name = name
        self.recall_limit = recall_limit
        self.recent_turns = recent_turns
        self.token_budget = token_budget

    def _gather_context(
        self, query: str
    ) -> tuple[tuple[ContextItem, ...], tuple[ContentEvent, ...]]:
        """Recent turns plus keyword matches: ranked items, and the content itself.

        Deleted content and content past its ``retain_until`` are left out.
        Rank is the position in the prompt: documents first, then messages,
        each in log order. The score is the keyword overlap (``None`` for a
        recent turn that matched nothing). Tokens are the estimate for the text
        as it is sent. If the total is over the budget, the items that matter
        least go first: recent turns that matched nothing, then the weakest
        matches, oldest first. Ranks are then counted again.
        """
        state = self._memory.replay()
        now = datetime.now(timezone.utc)
        expired = {item.id for item in state.expired(now)}
        kept = [m for m in state.visible_messages if m.id not in expired]
        recent = {m.id for m in kept[-self.recent_turns :]}
        found = {
            hit.item.id: hit
            for hit in search_scored(state, query, limit=self.recall_limit, as_of=now)
        }
        by_id = {item.id: item for item in kept[-self.recent_turns :]}
        by_id.update({key: hit.item for key, hit in found.items()})
        chosen: list[tuple[ContentEvent, float | None, str, int]] = []
        for item in by_id.values():
            hit = found.get(item.id)
            if hit is not None and item.id in recent:
                why = f"recent turn; {hit.why}"
            elif hit is not None:
                why = hit.why
            else:
                why = "recent turn"
            text = render_item(item, max_chars=_MAX_DOCUMENT_CHARS)
            score = None if hit is None else float(hit.score)
            chosen.append((item, score, why, estimate_tokens(text)))
        # drop order: unmatched first, then lowest score, then oldest
        by_priority = sorted(
            chosen, key=lambda c: (c[1] is not None, c[1] or 0.0, c[0].seq)
        )
        used = sum(c[3] for c in chosen)
        dropped = set()
        for entry in by_priority:
            if used <= self.token_budget:
                break
            dropped.add(entry[0].id)
            used -= entry[3]
        kept_entries = [c for c in chosen if c[0].id not in dropped]
        kept_entries.sort(key=lambda c: (not isinstance(c[0], Document), c[0].seq))
        entries = tuple(
            ContextItem(id=item.id, rank=rank, score=score, why=why, tokens=tokens)
            for rank, (item, score, why, tokens) in enumerate(kept_entries, start=1)
        )
        return entries, tuple(c[0] for c in kept_entries)

    def reply(self, prompt: str, *, speaker: str, session_id: str | None = None) -> Reply:
        """Log the incoming message, record the context, ask the LLM, log its reply."""
        self._memory.add_message(
            Message(speaker=speaker, content=prompt, source="chat", session_id=session_id)
        )
        entries, items = self._gather_context(prompt)
        context = self._memory.record_context(
            Context(
                query=prompt,
                token_budget=self.token_budget,
                policy=POLICY,
                policy_version=POLICY_VERSION,
                items=entries,
                source="chat",
                actor=self.name,
                session_id=session_id,
            )
        )
        completion = self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": _format_context(items)},
            ],
        )
        content = completion.choices[0].message.content or "(empty reply)"
        message = self._memory.add_message(
            Message(
                speaker=self.name,
                content=content,
                source="chat",
                actor=self.name,
                session_id=session_id,
            )
        )
        return Reply(message=message, context=context, items=items)
