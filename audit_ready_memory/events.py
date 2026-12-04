"""Event schema for the append-only memory log.

Memory is a sequence of immutable, time-stamped events. Four kinds exist:

- ``Message``: episodic memory — one conversational turn (human or AI).
- ``Document``: semantic memory — data a user uploaded (text extracted).
- ``Context``: one AI call — records which memories entered the AI's
  context, in what order, chosen by which named method, under which token
  budget, so reads are auditable, not just writes.
- ``Deletion``: an explicit lifecycle action — deletion is itself an
  appended event, never an in-place mutation.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal, Union
from uuid import UUID, uuid4

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    TypeAdapter,
    field_validator,
    model_validator,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class BaseEvent(BaseModel, frozen=True):
    id: UUID = Field(default_factory=uuid4)
    timestamp: AwareDatetime = Field(default_factory=_utc_now)
    # Total-order position in the log; assigned by the store at append time.
    seq: int | None = None
    session_id: str | None = None
    source: str = "unknown"
    actor: str | None = None

    @field_validator("timestamp")
    @classmethod
    def _normalize_to_utc(cls, value: datetime) -> datetime:
        return value.astimezone(timezone.utc)


class Message(BaseEvent, frozen=True):
    """Episodic memory: one conversational turn."""

    kind: Literal["message"] = "message"
    speaker: str = Field(min_length=1)
    content: str = Field(min_length=1)
    # Position within its session, counting from 1; assigned by the store.
    turn: int | None = Field(default=None, ge=1)
    retain_until: AwareDatetime | None = None

    @field_validator("retain_until")
    @classmethod
    def _retain_until_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(timezone.utc) if value is not None else None


class Document(BaseEvent, frozen=True):
    """Semantic memory: data a user uploaded, stored as extracted text."""

    kind: Literal["document"] = "document"
    name: str = Field(min_length=1)
    media_type: str = "text/plain"
    text: str = Field(min_length=1)
    sha256: str | None = None
    retain_until: AwareDatetime | None = None

    @field_validator("retain_until")
    @classmethod
    def _retain_until_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(timezone.utc) if value is not None else None


class ContextItem(BaseModel, frozen=True):
    """One stored item that went into a context, and why."""

    id: UUID
    rank: int = Field(ge=1)
    score: float | None = None
    why: str = Field(min_length=1)
    tokens: int | None = Field(default=None, ge=0)


class Context(BaseEvent, frozen=True):
    """One AI call: which stored memories entered its context, and why.

    ``items`` are in rank order, ranks count from 1 without gaps, and an id
    appears once. When every item states its tokens, the sum may not exceed
    ``token_budget``.
    """

    kind: Literal["context"] = "context"
    query: str = Field(min_length=1)
    token_budget: int = Field(gt=0)
    policy: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    items: tuple[ContextItem, ...] = ()

    @model_validator(mode="after")
    def _check_items(self) -> Context:
        ranks = [item.rank for item in self.items]
        if ranks != list(range(1, len(ranks) + 1)):
            raise ValueError(f"item ranks must be 1..{len(ranks)} in order, got {ranks}")
        ids = [item.id for item in self.items]
        if len(set(ids)) != len(ids):
            raise ValueError("an item may appear only once in a context")
        if self.items and all(item.tokens is not None for item in self.items):
            used = sum(item.tokens for item in self.items)
            if used > self.token_budget:
                raise ValueError(
                    f"items use {used} tokens, over the budget of {self.token_budget}"
                )
        return self


class Deletion(BaseEvent, frozen=True):
    """A tombstone: the targets stay in the log but are no longer readable."""

    kind: Literal["deletion"] = "deletion"
    targets: tuple[UUID, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    requested_by: str | None = None


Event = Annotated[
    Union[Message, Document, Context, Deletion],
    Field(discriminator="kind"),
]

event_adapter: TypeAdapter[Event] = TypeAdapter(Event)


def event_from_dict(data: dict) -> Message | Document | Context | Deletion:
    """Validate a raw mapping into the concrete event type."""
    return event_adapter.validate_python(data)


def event_to_dict(event: BaseEvent) -> dict:
    """Serialize an event to a JSON-compatible mapping."""
    return event.model_dump(mode="json")
