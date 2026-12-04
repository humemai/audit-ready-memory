"""Tests for deterministic replay (pure fold over event lists)."""

from datetime import datetime, timezone

import pytest

from audit_ready_memory import (
    Context,
    ContextItem,
    Deletion,
    Document,
    Message,
    replay,
)


def _message(content: str, seq: int) -> Message:
    return Message(speaker="user", content=content).model_copy(update={"seq": seq})


def _document(name: str, seq: int) -> Document:
    return Document(name=name, text=f"text of {name}").model_copy(update={"seq": seq})


def _context(item, query, when, seq):
    return Context(
        query=query,
        token_budget=100,
        policy="keyword_overlap",
        policy_version="1",
        items=(ContextItem(id=item.id, rank=1, why="matched", tokens=3),),
        timestamp=when,
    ).model_copy(update={"seq": seq})


class TestReplayFunction:
    def test_empty_log(self):
        state = replay([])
        assert state.messages == ()
        assert state.documents == ()
        assert state.visible_messages == ()
        assert state.last_seq is None

    def test_messages_accumulate_in_order(self):
        a, b = _message("a", 0), _message("b", 1)
        state = replay([a, b])
        assert state.messages == (a, b)
        assert state.last_seq == 1

    def test_documents_accumulate(self):
        m = _message("hi", 0)
        d = _document("report.txt", 1)
        state = replay([m, d])
        assert state.documents == (d,)
        assert state.visible_documents == (d,)

    def test_deletion_hides_message(self):
        a, b = _message("a", 0), _message("b", 1)
        deletion = Deletion(targets=(a.id,), reason="user request").model_copy(
            update={"seq": 2}
        )
        state = replay([a, b, deletion])
        assert state.visible_messages == (b,)
        assert state.is_deleted(a.id)
        assert state.deleted[a.id] is deletion
        # the log keeps the full history: deletion is a tombstone, not erasure
        assert state.messages == (a, b)

    def test_deletion_hides_document(self):
        d = _document("report.txt", 0)
        deletion = Deletion(targets=(d.id,), reason="gdpr request").model_copy(
            update={"seq": 1}
        )
        state = replay([d, deletion])
        assert state.visible_documents == ()
        assert state.documents == (d,)

    def test_first_deletion_wins(self):
        a = _message("a", 0)
        first = Deletion(targets=(a.id,), reason="resident asked").model_copy(
            update={"seq": 1}
        )
        second = Deletion(targets=(a.id,), reason="routine cleanup").model_copy(
            update={"seq": 2}
        )
        state = replay([a, first, second])
        assert state.deleted[a.id] is first
        assert state.visible_messages == ()
        assert state.last_seq == 2

    def test_context_updates_usage_numbers(self):
        a = _message("a", 0)
        t1 = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)
        t2 = datetime(2026, 6, 10, 13, 0, tzinfo=timezone.utc)
        r1 = _context(a, "q1", t1, 1)
        r2 = _context(a, "q2", t2, 2)
        state = replay([a, r1, r2])
        stats = state.recall_stats[a.id]
        assert stats.num_recalled == 2
        assert stats.last_accessed == t2
        assert stats.time_added == a.timestamp

    def test_an_unused_item_has_zero_use_and_no_last_access(self):
        a = _message("a", 0)
        stats = replay([a]).recall_stats[a.id]
        assert (stats.num_recalled, stats.last_accessed) == (0, None)
        assert stats.time_added == a.timestamp

    def test_deleted_items_have_no_live_usage_numbers(self):
        a, b = _message("a", 0), _message("b", 1)
        used = _context(a, "q", datetime(2026, 6, 10, tzinfo=timezone.utc), 2)
        deletion = Deletion(targets=(a.id,), reason="r").model_copy(update={"seq": 3})
        state = replay([a, b, used, deletion])
        assert set(state.recall_stats) == {b.id}
        assert replay([a, b, used]).recall_stats[a.id].num_recalled == 1

    def test_up_to_seq_stops_the_fold(self):
        a = _message("a", 0)
        used = _context(a, "q", datetime(2026, 6, 10, tzinfo=timezone.utc), 1)
        deletion = Deletion(targets=(a.id,), reason="r").model_copy(update={"seq": 2})
        log = [a, used, deletion]
        assert replay(log, up_to_seq=0).contexts == ()
        assert replay(log, up_to_seq=1).contexts == (used,)
        assert replay(log, up_to_seq=1).deleted == {}
        assert replay(log, up_to_seq=1).last_seq == 1
        assert replay(log, up_to_seq=2).deleted == {a.id: deletion}

    def test_deterministic(self):
        a, b = _message("a", 0), _message("b", 1)
        deletion = Deletion(targets=(b.id,), reason="r").model_copy(update={"seq": 2})
        events = [a, b, deletion]
        assert replay(events) == replay(events)

    def test_rejects_unsequenced_event(self):
        with pytest.raises(ValueError):
            replay([Message(speaker="user", content="no seq")])

    def test_rejects_out_of_order(self):
        with pytest.raises(ValueError):
            replay([_message("b", 1), _message("a", 0)])
