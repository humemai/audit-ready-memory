"""Tests for the assistant loop, using a stub LLM client (no network)."""

from types import SimpleNamespace

import pytest

from audit_ready_memory import (
    Assistant,
    Document,
    Memory,
    Message,
    MissingAPIKeyError,
)


class StubClient:
    """OpenAI-compatible stub that records calls and returns a canned reply."""

    def __init__(self, reply_text="canned reply"):
        self.calls = []
        completions = SimpleNamespace(create=self._create)
        self.chat = SimpleNamespace(completions=completions)
        self._reply_text = reply_text

    def _create(self, *, model, messages):
        self.calls.append({"model": model, "messages": messages})
        message = SimpleNamespace(content=self._reply_text)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@pytest.fixture
def memory(tmp_path):
    with Memory(tmp_path / "db") as m:
        yield m


def make_assistant(memory, **kwargs) -> tuple[Assistant, StubClient]:
    client = StubClient(**kwargs)
    return Assistant(memory, client=client, name="humemai"), client


class TestMissingKey:
    def test_raises_without_key_or_client(self, memory, monkeypatch):
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        with pytest.raises(MissingAPIKeyError):
            Assistant(memory)


class TestReply:
    def test_logs_question_context_and_answer(self, memory):
        assistant, _ = make_assistant(memory)
        reply = assistant.reply("what is the budget?", speaker="anna")
        kinds = [event.kind for event in memory.events()]
        assert kinds == ["message", "context", "message"]
        assert reply.message.speaker == "humemai"
        assert reply.message.content == "canned reply"
        assert memory.get(reply.context.id) == reply.context

    def test_context_matches_what_is_sent_to_llm(self, memory):
        memory.add_message(Message(speaker="bob", content="the budget is 10k"))
        memory.add_document(Document(name="budget-plan.txt", text="spend wisely"))
        assistant, client = make_assistant(memory)
        reply = assistant.reply("what is the budget?", speaker="anna")
        prompt_text = client.calls[0]["messages"][1]["content"]
        ids = [entry.id for entry in reply.context.items]
        for item in reply.items:
            assert item.id in ids
        assert "the budget is 10k" in prompt_text
        assert "spend wisely" in prompt_text
        assert ids == [item.id for item in reply.items]
        assert prompt_text.index("spend wisely") < prompt_text.index("the budget is 10k")

    def test_deleted_content_never_enters_context(self, memory):
        secret = memory.add_message(Message(speaker="bob", content="budget secret"))
        memory.delete((secret.id,), reason="user request")
        assistant, client = make_assistant(memory)
        reply = assistant.reply("tell me about the budget", speaker="anna")
        prompt_text = client.calls[0]["messages"][1]["content"]
        assert "budget secret" not in prompt_text
        assert secret.id not in [entry.id for entry in reply.context.items]

    def test_context_recorded_before_llm_reply(self, memory):
        assistant, _ = make_assistant(memory)
        reply = assistant.reply("hello", speaker="anna")
        assert reply.context.seq < reply.message.seq

    def test_system_prompt_is_first_message(self, memory):
        assistant, client = make_assistant(memory)
        assistant.reply("hello", speaker="anna")
        assert client.calls[0]["messages"][0]["role"] == "system"
        assert client.calls[0]["messages"][0]["content"] == assistant.system_prompt

    def test_session_id_propagates(self, memory):
        assistant, _ = make_assistant(memory)
        assistant.reply("hello", speaker="anna", session_id="s1")
        assert all(event.session_id == "s1" for event in memory.events())


class TestContextRecord:
    def test_names_the_method_budget_and_tokens(self, memory):
        memory.add_message(Message(speaker="bob", content="the budget is 10k"))
        memory.add_document(Document(name="plan.txt", text="x" * 40))
        memory.add_message(Message(speaker="bob", content="lunch was good"))
        assistant, _ = make_assistant(memory)
        context = assistant.reply("what is the budget?", speaker="anna").context
        assert context.policy == "recent_turns_plus_keyword_overlap"
        assert context.policy_version == "1"
        assert context.token_budget == assistant.token_budget
        assert [entry.rank for entry in context.items] == list(
            range(1, len(context.items) + 1)
        )
        assert all(entry.tokens for entry in context.items)

    def test_score_and_reason_say_how_each_item_got_in(self, memory):
        matched = memory.add_message(Message(speaker="bob", content="the budget is 10k"))
        chatter = memory.add_message(Message(speaker="bob", content="lunch was good"))
        assistant, _ = make_assistant(memory)
        context = assistant.reply("budget", speaker="anna").context
        by_id = {entry.id: entry for entry in context.items}
        assert by_id[matched.id].score == 1.0
        assert "recent turn" in by_id[matched.id].why
        assert "matched query terms: budget" in by_id[matched.id].why
        assert by_id[chatter.id].score is None
        assert by_id[chatter.id].why == "recent turn"

    def test_a_small_budget_drops_the_least_useful_items_first(self, memory):
        chatter = memory.add_message(Message(speaker="bob", content="lunch was good"))
        matched = memory.add_message(Message(speaker="bob", content="the budget is 10k"))
        assistant, client = make_assistant(memory)
        # "bob: the budget is 10k" is 6 tokens, "anna: budget" 3, the chatter 5
        assistant.token_budget = 10
        reply = assistant.reply("budget", speaker="anna")
        ids = [entry.id for entry in reply.context.items]
        assert matched.id in ids and chatter.id not in ids
        assert sum(entry.tokens for entry in reply.context.items) <= 10
        prompt_text = client.calls[0]["messages"][1]["content"]
        assert "lunch was good" not in prompt_text
        assert [item.id for item in reply.items] == ids

    def test_the_record_lists_what_was_sent_and_nothing_else(self, memory):
        memory.add_message(Message(speaker="bob", content="the budget is 10k"))
        assistant, client = make_assistant(memory)
        reply = assistant.reply("budget", speaker="anna")
        prompt_text = client.calls[0]["messages"][1]["content"]
        assert len(reply.items) == len(reply.context.items) > 0
        for item in reply.items:
            assert item.content in prompt_text
