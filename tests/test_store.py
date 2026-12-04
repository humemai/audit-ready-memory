"""Tests for the ArcadeDB-backed append-only memory."""

from uuid import uuid4

import pytest

from audit_ready_memory import (
    Context,
    ContextItem,
    Deletion,
    Document,
    Memory,
    Message,
)


def _context(*ids, query="q"):
    return Context(
        query=query,
        token_budget=1000,
        policy="by_hand",
        policy_version="1",
        items=tuple(
            ContextItem(id=item_id, rank=rank, why="chosen by hand")
            for rank, item_id in enumerate(ids, start=1)
        ),
    )


@pytest.fixture
def memory(tmp_path):
    with Memory(tmp_path / "db") as m:
        yield m


class TestAddMessage:
    def test_assigns_monotonic_seq(self, memory):
        first = memory.add_message(Message(speaker="user", content="one"))
        second = memory.add_message(Message(speaker="user", content="two"))
        assert first.seq == 0
        assert second.seq == 1

    def test_original_event_unchanged(self, memory):
        event = Message(speaker="user", content="hi")
        stored = memory.add_message(event)
        assert event.seq is None
        assert stored.seq == 0
        assert stored.id == event.id

    def test_rejects_already_appended(self, memory):
        stored = memory.add_message(Message(speaker="user", content="hi"))
        with pytest.raises(ValueError):
            memory.add_message(stored)


class TestAddDocument:
    def test_stores_document(self, memory):
        doc = memory.add_document(
            Document(name="report.txt", text="Budget summary", actor="anna")
        )
        assert doc.seq == 0
        assert memory.get(doc.id) == doc

    def test_interleaves_with_messages(self, memory):
        m = memory.add_message(Message(speaker="user", content="hi"))
        d = memory.add_document(Document(name="report.txt", text="text"))
        assert (m.seq, d.seq) == (0, 1)
        assert memory.events() == [m, d]


class TestRecordContext:
    def test_records_context(self, memory):
        m = memory.add_message(Message(speaker="user", content="hi"))
        context = memory.record_context(_context(m.id, query="greeting"))
        assert context.seq == 1

    def test_document_recallable(self, memory):
        d = memory.add_document(Document(name="report.txt", text="text"))
        context = memory.record_context(_context(d.id, query="report"))
        assert [entry.id for entry in context.items] == [d.id]

    def test_unknown_target_rejected(self, memory):
        with pytest.raises(ValueError):
            memory.record_context(_context(uuid4()))

    def test_non_content_target_rejected(self, memory):
        m = memory.add_message(Message(speaker="user", content="hi"))
        context = memory.record_context(_context(m.id))
        with pytest.raises(ValueError):
            memory.record_context(_context(context.id, query="q2"))

    def test_empty_context_allowed(self, memory):
        context = memory.record_context(_context(query="nothing about cats"))
        assert context.seq == 0

    def test_round_trips_through_the_store(self, memory):
        m = memory.add_message(Message(speaker="user", content="hi"))
        d = memory.add_document(Document(name="a.txt", text="a"))
        context = memory.record_context(
            Context(
                query="q",
                token_budget=50,
                policy="by_hand",
                policy_version="2",
                items=(
                    ContextItem(id=d.id, rank=1, score=0.5, why="first", tokens=20),
                    ContextItem(id=m.id, rank=2, why="second"),
                ),
            )
        )
        assert memory.get(context.id) == context
        assert memory.events(kind="context") == [context]


class TestDelete:
    def test_tombstones_message(self, memory):
        keep = memory.add_message(Message(speaker="user", content="keep"))
        remove = memory.add_message(Message(speaker="user", content="remove"))
        deletion = memory.delete((remove.id,), reason="user request")
        assert isinstance(deletion, Deletion)
        state = memory.replay()
        assert state.visible_messages == (keep,)
        # the deletion itself is visible in the log
        assert memory.get(deletion.id) == deletion
        # and the tombstoned message is still in the log, just not readable
        assert memory.get(remove.id) == remove

    def test_tombstones_document(self, memory):
        d = memory.add_document(Document(name="report.txt", text="text"))
        memory.delete((d.id,), reason="gdpr request", requested_by="anna")
        assert memory.replay().visible_documents == ()

    def test_unknown_target_rejected(self, memory):
        with pytest.raises(ValueError):
            memory.delete((uuid4(),), reason="r")

    def test_non_content_target_rejected(self, memory):
        context = memory.record_context(_context())
        with pytest.raises(ValueError):
            memory.delete((context.id,), reason="r")


class TestLog:
    def test_events_in_log_order(self, memory):
        m = memory.add_message(Message(speaker="user", content="hi"))
        r = memory.record_context(_context(m.id))
        d = memory.delete((m.id,), reason="cleanup")
        assert memory.events() == [m, r, d]
        assert len(memory) == 3

    def test_filter_by_kind(self, memory):
        memory.add_message(Message(speaker="user", content="hi"))
        r = memory.record_context(_context())
        assert memory.events(kind="context") == [r]

    def test_filter_by_session(self, memory):
        a = memory.add_message(
            Message(speaker="user", content="s1 first", session_id="s1")
        )
        memory.add_message(Message(speaker="user", content="s2 only", session_id="s2"))
        b = memory.add_message(
            Message(speaker="user", content="s1 second", session_id="s1")
        )
        assert memory.events(session_id="s1") == [a, b]

    def test_get_missing_returns_none(self, memory):
        assert memory.get(uuid4()) is None


class TestReplay:
    def test_replay_full_state(self, memory):
        a = memory.add_message(Message(speaker="user", content="keep"))
        b = memory.add_message(Message(speaker="user", content="remove"))
        memory.record_context(_context(a.id))
        memory.delete((b.id,), reason="user request")
        state = memory.replay()
        assert state.visible_messages == (a,)
        assert state.recall_stats[a.id].num_recalled == 1

    def test_replay_at_past_point(self, memory):
        a = memory.add_message(Message(speaker="user", content="keep"))
        b = memory.add_message(Message(speaker="user", content="remove"))
        deletion = memory.delete((b.id,), reason="user request")
        before = memory.replay(up_to_seq=deletion.seq - 1)
        assert before.visible_messages == (a, b)
        after = memory.replay(up_to_seq=deletion.seq)
        assert after.visible_messages == (a,)


class TestPersistence:
    def test_survives_reopen(self, tmp_path):
        path = tmp_path / "db"
        with Memory(path) as memory:
            stored = memory.add_message(Message(speaker="user", content="persist me"))
        with Memory(path) as memory:
            assert memory.get(stored.id) == stored
            assert len(memory) == 1

    def test_seq_continues_after_reopen(self, tmp_path):
        path = tmp_path / "db"
        with Memory(path) as memory:
            memory.add_message(Message(speaker="user", content="first"))
        with Memory(path) as memory:
            second = memory.add_message(Message(speaker="user", content="second"))
            assert second.seq == 1

    def test_replay_identical_after_reopen(self, tmp_path):
        path = tmp_path / "db"
        with Memory(path) as memory:
            memory.add_message(Message(speaker="user", content="a"))
            b = memory.add_message(Message(speaker="user", content="b"))
            memory.delete((b.id,), reason="r")
            state_before = memory.replay()
        with Memory(path) as memory:
            assert memory.replay() == state_before
