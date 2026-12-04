"""The per-call context record: how it is written, replayed, queried, and kept after deletion."""

import re
from pathlib import Path

import arcadedb
import pytest

import audit_ready_memory
from audit_ready_memory import (
    Context,
    ContextItem,
    Document,
    Memory,
    Message,
    estimate_tokens,
    replay,
)

DOCS = Path(__file__).parent.parent / "docs" / "guide" / "memory-model.md"

# The two example queries of docs/guide/memory-model.md. A test below checks the page shows them.
USED_ITEM = (
    "MATCH (c:Context)-[i:INCLUDED]->(m:MemoryEvent {id: $id})\n"
    "RETURN c.seq AS context, i.rank AS rank, i.score AS score, i.why AS why\n"
    "ORDER BY context"
)
ITEMS_OF_CONTEXT = (
    "MATCH (c:Context {id: $id})-[i:INCLUDED]->(m:MemoryEvent)\n"
    "RETURN i.rank AS rank, m.seq AS item, i.score AS score, i.why AS why\n"
    "ORDER BY rank"
)


@pytest.fixture
def memory(tmp_path):
    with Memory(tmp_path / "db") as m:
        yield m


def _say(memory, content, speaker="anna", session_id=None):
    return memory.add_message(
        Message(speaker=speaker, content=content, session_id=session_id)
    )


def _by_hand(memory, *ids, budget=1000, query="q"):
    return memory.record_context(
        Context(
            query=query,
            token_budget=budget,
            policy="by_hand",
            policy_version="1",
            items=tuple(
                ContextItem(id=item_id, rank=rank, score=1.0 / rank, why=f"pick {rank}")
                for rank, item_id in enumerate(ids, start=1)
            ),
        )
    )


class TestRecall:
    def test_records_the_method_budget_and_ranked_items(self, memory):
        both = _say(memory, "pump code is 1234")
        one = _say(memory, "pump is old")
        _say(memory, "lunch")
        context, items = memory.recall("pump code", token_budget=500)
        assert (context.policy, context.policy_version) == ("keyword_overlap", "1")
        assert context.token_budget == 500
        assert [item.id for item in items] == [both.id, one.id]
        first, second = context.items
        assert (first.id, first.rank, first.score) == (both.id, 1, 2.0)
        assert first.why == "matched query terms: code, pump"
        assert (second.id, second.rank, second.score) == (one.id, 2, 1.0)
        assert first.tokens == estimate_tokens("anna: pump code is 1234")

    def test_an_item_that_does_not_fit_is_left_out_and_the_next_is_tried(self, memory):
        big = memory.add_document(Document(name="big.txt", text="pump " * 200))
        small = _say(memory, "pump ok")
        context, items = memory.recall("pump", token_budget=50)
        assert big.id not in [entry.id for entry in context.items]
        assert [item.id for item in items] == [small.id]
        assert [entry.rank for entry in context.items] == [1]
        assert sum(entry.tokens for entry in context.items) <= 50

    def test_nothing_deleted_is_ever_returned(self, memory):
        secret = _say(memory, "pump secret")
        memory.delete((secret.id,), reason="asked")
        context, items = memory.recall("pump secret")
        assert items == [] and context.items == ()


class TestReplayOfContexts:
    def test_exact_items_come_from_the_log_without_a_model(self, memory):
        a = _say(memory, "pump a")
        b = _say(memory, "pump b")
        recorded = _by_hand(memory, b.id, a.id, budget=77)
        state = memory.replay()
        assert state.contexts == (recorded,)
        entries = state.context_entries(recorded)
        assert [(e.item.rank, e.item.id, e.item.score, e.item.why) for e in entries] == [
            (1, b.id, 1.0, "pick 1"),
            (2, a.id, 0.5, "pick 2"),
        ]
        assert (recorded.policy, recorded.token_budget) == ("by_hand", 77)

    def test_a_deleted_item_stays_listed_marked_with_its_tombstone(self, memory):
        a = _say(memory, "keep")
        b = _say(memory, "remove")
        context = _by_hand(memory, a.id, b.id)
        tombstone = memory.delete((b.id,), reason="asked")
        state = memory.replay()
        live, gone = state.context_entries(state.contexts[0])
        assert not live.deleted and live.deleted_by is None
        assert gone.deleted and gone.deleted_by == tombstone
        assert [e.item for e in (live, gone)] == list(context.items)
        # the entry holds an id, never the removed content
        assert "remove" not in repr(gone)

    def test_the_state_as_of_an_event_has_the_contexts_and_marks_of_then(self, memory):
        a = _say(memory, "x")
        context = _by_hand(memory, a.id)
        deletion = memory.delete((a.id,), reason="r")
        before = memory.replay(up_to_seq=context.seq)
        assert before.contexts == (context,)
        assert not before.context_entries(context)[0].deleted
        assert memory.replay(up_to_seq=a.seq).contexts == ()
        after = memory.replay(up_to_seq=deletion.seq)
        assert after.context_entries(context)[0].deleted_by == deletion

    def test_replay_of_the_exported_log_rebuilds_the_contexts(self, memory):
        a = _say(memory, "x")
        _by_hand(memory, a.id)
        events = memory.events()
        assert replay(events).contexts == memory.replay().contexts

    def test_an_old_context_stays_readable_in_the_audit_view_after_deletion(self, memory):
        a = _say(memory, "pump code 1234")
        context, _ = memory.recall("pump")
        memory.delete((a.id,), reason="asked")
        assert memory.get(context.id) == context
        rows = memory.query(USED_ITEM, {"id": str(a.id)})
        assert [row["context"] for row in rows] == [context.seq]


class TestUsageNumbers:
    def test_come_from_the_contexts_and_are_not_stored(self, memory):
        a = _say(memory, "pump a")
        b = _say(memory, "lunch")
        first, _ = memory.recall("pump")
        second, _ = memory.recall("pump")
        stats = memory.replay().recall_stats
        assert stats[a.id].num_recalled == 2
        assert stats[a.id].last_accessed == second.timestamp
        assert stats[a.id].time_added == a.timestamp
        assert stats[b.id].num_recalled == 0 and stats[b.id].last_accessed is None
        # as of the first context, only one use had happened
        earlier = memory.replay(up_to_seq=first.seq).recall_stats[a.id]
        assert earlier.num_recalled == 1 and earlier.last_accessed == first.timestamp
        # nothing but the log holds them
        assert "num_recalled" not in str(memory.get(a.id).model_dump())

    def test_a_deleted_item_has_no_live_numbers_but_its_context_is_kept(self, memory):
        a = _say(memory, "pump a")
        memory.recall("pump")
        memory.delete((a.id,), reason="r")
        state = memory.replay()
        assert a.id not in state.recall_stats
        assert len(state.contexts) == 1


class TestCypherQueries:
    def test_every_context_that_used_an_item_including_after_it_is_deleted(self, memory):
        a = _say(memory, "pump a")
        _say(memory, "pump b")
        first, _ = memory.recall("pump")
        second, _ = memory.recall("pump a")
        other, _ = memory.recall("pump b", limit=1)
        memory.delete((a.id,), reason="r")
        rows = memory.query(USED_ITEM, {"id": str(a.id)})
        assert [row["context"] for row in rows] == [first.seq, second.seq]
        assert [row["rank"] for row in rows] == [1, 1]
        assert rows[0]["why"] == "matched query terms: pump"
        assert rows[1]["score"] == 2.0
        assert other.seq not in [row["context"] for row in rows]

    def test_every_item_a_context_used_in_rank_order(self, memory):
        a = _say(memory, "pump")
        b = _say(memory, "pump pump code")
        c = _say(memory, "pump code")
        context, _ = memory.recall("pump code")
        rows = memory.query(ITEMS_OF_CONTEXT, {"id": str(context.id)})
        assert [row["rank"] for row in rows] == [1, 2, 3]
        assert [row["item"] for row in rows] == [b.seq, c.seq, a.seq]
        assert [row["score"] for row in rows] == [2.0, 2.0, 1.0]
        assert [row["why"] for row in rows] == [
            "matched query terms: code, pump",
            "matched query terms: code, pump",
            "matched query terms: pump",
        ]

    def test_an_item_without_a_score_has_no_score_on_its_edge(self, memory):
        a = _say(memory, "x")
        context = memory.record_context(
            Context(
                query="q",
                token_budget=10,
                policy="p",
                policy_version="1",
                items=(ContextItem(id=a.id, rank=1, why="w"),),
            )
        )
        rows = memory.query(ITEMS_OF_CONTEXT, {"id": str(context.id)})
        assert rows[0]["score"] is None

    def test_the_documentation_shows_these_queries(self):
        page = DOCS.read_text(encoding="utf-8")
        blocks = re.findall(r"```cypher\n(.*?)```", page, flags=re.S)
        assert USED_ITEM + "\n" in blocks
        assert ITEMS_OF_CONTEXT + "\n" in blocks

    def test_the_edges_are_exactly_the_ones_the_log_implies(self, memory):
        _say(memory, "pump a", session_id="s")
        _say(memory, "pump b", session_id="s")
        memory.recall("pump")
        memory.recall("a")
        expected = {
            (context.seq, item.rank, memory.get(item.id).seq)
            for context in memory.events(kind="context")
            for item in context.items
        }
        rows = memory.query(
            "MATCH (c:Context)-[i:INCLUDED]->(m:MemoryEvent) "
            "RETURN c.seq AS c, i.rank AS rank, m.seq AS m"
        )
        assert {(row["c"], row["rank"], row["m"]) for row in rows} == expected
        assert len(rows) == len(expected)


class TestSessionsAndActors:
    def test_a_message_links_to_its_session_and_speaker(self, memory):
        first = _say(memory, "one", "anna", "s1")
        second = _say(memory, "two", "bob", "s1")
        third = _say(memory, "three", "anna", "s2")
        rows = memory.query(
            "MATCH (m:Message)-[:IN_SESSION]->(s:Session) "
            "RETURN m.seq AS seq, s.id AS session ORDER BY seq"
        )
        assert [(r["seq"], r["session"]) for r in rows] == [
            (first.seq, "s1"),
            (second.seq, "s1"),
            (third.seq, "s2"),
        ]
        rows = memory.query(
            "MATCH (m:Message)-[:SPOKEN_BY]->(a:Actor) "
            "RETURN m.seq AS seq, a.name AS who ORDER BY seq"
        )
        assert [(r["seq"], r["who"]) for r in rows] == [
            (first.seq, "anna"),
            (second.seq, "bob"),
            (third.seq, "anna"),
        ]

    def test_each_is_created_once_when_first_seen(self, memory):
        for index in range(3):
            _say(memory, f"m{index}", "anna", "s1")
        _say(memory, "other", "bob", "s2")
        sessions = memory.query("MATCH (s:Session) RETURN s.id AS id ORDER BY id")
        actors = memory.query("MATCH (a:Actor) RETURN a.name AS name ORDER BY name")
        assert [row["id"] for row in sessions] == ["s1", "s2"]
        assert [row["name"] for row in actors] == ["anna", "bob"]

    def test_the_nodes_are_not_events(self, memory):
        _say(memory, "one", "anna", "s1")
        assert len(memory) == 1

    def test_a_message_without_a_session_has_no_session_node(self, memory):
        _say(memory, "one")
        assert memory.query("MATCH (s:Session) RETURN s") == []
        assert len(memory.query("MATCH (:Message)-[:SPOKEN_BY]->(:Actor) RETURN 1")) == 1

    def test_reopening_does_not_duplicate_them(self, tmp_path):
        path = tmp_path / "db"
        with Memory(path) as memory:
            _say(memory, "one", "anna", "s1")
        with Memory(path) as memory:
            _say(memory, "two", "anna", "s1")
            assert len(memory.query("MATCH (s:Session) RETURN s")) == 1
            assert len(memory.query("MATCH (a:Actor) RETURN a")) == 1
            assert len(memory.query("MATCH ()-[:IN_SESSION]->() RETURN 1")) == 2

    def test_speaker_and_session_stay_on_the_event_so_replay_needs_no_edges(self, memory):
        message = _say(memory, "one", "anna", "s1")
        again = memory.events()[0]
        assert (again.speaker, again.session_id) == ("anna", "s1")
        assert replay(memory.events()).messages == (message,)


class TestTurn:
    def test_counts_from_one_within_each_session(self, memory):
        turns = [
            _say(memory, "a1", session_id="a").turn,
            _say(memory, "b1", session_id="b").turn,
            _say(memory, "a2", session_id="a").turn,
            _say(memory, "n1").turn,
            _say(memory, "n2").turn,
        ]
        assert turns == [1, 1, 2, 1, 2]

    def test_is_on_the_node_and_in_the_replayed_event(self, memory):
        _say(memory, "a1", session_id="a")
        _say(memory, "a2", session_id="a")
        rows = memory.query("MATCH (m:Message) RETURN m.turn AS turn ORDER BY turn")
        assert [row["turn"] for row in rows] == [1, 2]
        assert [m.turn for m in memory.replay().messages] == [1, 2]

    def test_continues_after_reopening(self, tmp_path):
        path = tmp_path / "db"
        with Memory(path) as memory:
            _say(memory, "one", session_id="a")
        with Memory(path) as memory:
            assert _say(memory, "two", session_id="a").turn == 2

    def test_the_caller_cannot_set_it(self, memory):
        with pytest.raises(ValueError, match="turn"):
            memory.add_message(Message(speaker="anna", content="x", turn=5))


class TestHardCut:
    def test_recall_event_is_gone(self):
        assert not hasattr(audit_ready_memory, "Recall")
        assert not hasattr(Memory, "record_recall")

    def test_a_database_of_the_previous_layout_is_refused(self, tmp_path):
        path = str(tmp_path / "previous")
        db = arcadedb.create_database(path)
        db.command("sql", "CREATE VERTEX TYPE MemoryEvent")
        db.close()
        with pytest.raises(ValueError, match="older layout"):
            Memory(path)


class TestEstimateTokens:
    @pytest.mark.parametrize(
        ("text", "tokens"), [("", 0), ("a", 1), ("abcd", 1), ("abcde", 2), ("x" * 40, 10)]
    )
    def test_one_token_per_four_characters_rounded_up(self, text, tokens):
        assert estimate_tokens(text) == tokens

