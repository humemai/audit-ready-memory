"""Tests for the event schema."""

from datetime import datetime, timezone, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from audit_ready_memory import (
    Context,
    ContextItem,
    Deletion,
    Document,
    Message,
    event_from_dict,
    event_to_dict,
)


class TestMessage:
    def test_minimal_creation(self):
        event = Message(speaker="user", content="Hello")
        assert event.kind == "message"
        assert event.speaker == "user"
        assert event.content == "Hello"
        assert event.id is not None
        assert event.timestamp.tzinfo == timezone.utc
        assert event.seq is None
        assert event.source == "unknown"
        assert event.actor is None

    def test_empty_content_rejected(self):
        with pytest.raises(ValidationError):
            Message(speaker="user", content="")

    def test_empty_speaker_rejected(self):
        with pytest.raises(ValidationError):
            Message(speaker="", content="Hello")

    def test_naive_timestamp_rejected(self):
        with pytest.raises(ValidationError):
            Message(
                speaker="user",
                content="Hello",
                timestamp=datetime(2026, 6, 10, 12, 0, 0),
            )

    def test_timestamp_normalized_to_utc(self):
        cest = timezone(timedelta(hours=2))
        event = Message(
            speaker="user",
            content="Hello",
            timestamp=datetime(2026, 6, 10, 14, 0, 0, tzinfo=cest),
        )
        assert event.timestamp.tzinfo == timezone.utc
        assert event.timestamp.hour == 12

    def test_immutable(self):
        event = Message(speaker="user", content="Hello")
        with pytest.raises(ValidationError):
            event.content = "Changed"

    def test_retain_until(self):
        until = datetime(2027, 1, 1, tzinfo=timezone.utc)
        event = Message(speaker="user", content="Hello", retain_until=until)
        assert event.retain_until == until


class TestDocument:
    def test_minimal_creation(self):
        event = Document(name="report.txt", text="Budget summary")
        assert event.kind == "document"
        assert event.name == "report.txt"
        assert event.text == "Budget summary"
        assert event.media_type == "text/plain"
        assert event.sha256 is None

    def test_empty_name_rejected(self):
        with pytest.raises(ValidationError):
            Document(name="", text="content")

    def test_empty_text_rejected(self):
        with pytest.raises(ValidationError):
            Document(name="report.txt", text="")

    def test_with_metadata(self):
        event = Document(
            name="report.pdf",
            media_type="application/pdf",
            text="extracted text",
            sha256="a" * 64,
            actor="anna",
        )
        assert event.media_type == "application/pdf"
        assert event.sha256 == "a" * 64
        assert event.actor == "anna"


def _item(rank, tokens=None, **extra):
    return ContextItem(id=uuid4(), rank=rank, why="matched query terms", tokens=tokens, **extra)


def _context(items=(), **extra):
    fields = {
        "query": "what did the user say?",
        "token_budget": 100,
        "policy": "keyword_overlap",
        "policy_version": "1",
        "items": items,
    }
    return Context(**{**fields, **extra})


class TestContext:
    def test_records_items_with_rank_score_and_reason(self):
        items = (_item(1, tokens=10, score=2.0), _item(2, tokens=5))
        event = _context(items)
        assert event.kind == "context"
        assert event.items == items
        assert event.items[0].score == 2.0
        assert event.items[1].score is None
        assert (event.policy, event.policy_version, event.token_budget) == (
            "keyword_overlap",
            "1",
            100,
        )

    def test_empty_context_allowed(self):
        assert _context().items == ()

    def test_empty_query_rejected(self):
        with pytest.raises(ValidationError):
            _context(query="")

    @pytest.mark.parametrize("budget", [0, -1])
    def test_budget_must_be_positive(self, budget):
        with pytest.raises(ValidationError):
            _context(token_budget=budget)

    def test_budget_is_required(self):
        with pytest.raises(ValidationError):
            Context(query="q", policy="p", policy_version="1")

    @pytest.mark.parametrize("field", ["policy", "policy_version"])
    def test_policy_and_version_are_required_and_not_empty(self, field):
        with pytest.raises(ValidationError):
            _context(**{field: ""})

    @pytest.mark.parametrize("ranks", [[2], [1, 3], [2, 1], [1, 1]])
    def test_ranks_must_run_from_one_without_gaps(self, ranks):
        with pytest.raises(ValidationError, match="ranks"):
            _context(tuple(_item(rank) for rank in ranks))

    def test_rank_zero_rejected(self):
        with pytest.raises(ValidationError):
            _item(0)

    def test_an_id_may_appear_only_once(self):
        first = _item(1)
        again = ContextItem(id=first.id, rank=2, why="again")
        with pytest.raises(ValidationError, match="only once"):
            _context((first, again))

    def test_tokens_may_not_exceed_the_budget(self):
        with pytest.raises(ValidationError, match="budget"):
            _context((_item(1, tokens=60), _item(2, tokens=41)))

    def test_tokens_at_the_budget_pass(self):
        assert _context((_item(1, tokens=60), _item(2, tokens=40)))

    def test_budget_is_not_checked_when_a_count_is_missing(self):
        assert _context((_item(1, tokens=500), _item(2)))

    def test_item_needs_a_reason(self):
        with pytest.raises(ValidationError):
            ContextItem(id=uuid4(), rank=1, why="")

    def test_immutable(self):
        with pytest.raises(ValidationError):
            _context().policy = "other"


class TestDeletion:
    def test_requires_targets(self):
        with pytest.raises(ValidationError):
            Deletion(targets=(), reason="user request")

    def test_requires_reason(self):
        with pytest.raises(ValidationError):
            Deletion(targets=(uuid4(),), reason="")

    def test_creation(self):
        target = uuid4()
        event = Deletion(
            targets=(target,),
            reason="user request",
            requested_by="user-42",
        )
        assert event.kind == "deletion"
        assert event.targets == (target,)


class TestSerialization:
    @pytest.mark.parametrize(
        "event",
        [
            Message(
                speaker="assistant",
                content="Hi there",
                session_id="s1",
                source="chat",
                actor="agent-1",
            ),
            Document(name="report.txt", text="Budget summary", actor="anna"),
            _context((_item(1, tokens=3, score=1.5),)),
            Deletion(targets=(uuid4(),), reason="gdpr request"),
        ],
    )
    def test_round_trip(self, event):
        data = event_to_dict(event)
        restored = event_from_dict(data)
        assert restored == event

    def test_kind_discriminates(self):
        data = event_to_dict(Message(speaker="user", content="Hello"))
        restored = event_from_dict(data)
        assert isinstance(restored, Message)

    def test_unknown_kind_rejected(self):
        data = event_to_dict(Message(speaker="user", content="Hello"))
        data["kind"] = "mystery"
        with pytest.raises(ValidationError):
            event_from_dict(data)
