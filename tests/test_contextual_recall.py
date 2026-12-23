"""Personal history must have a source, including across short follow-ups."""

from unittest.mock import Mock

import pytest

from nova import chat
from nova.models import ModelManager
from nova.recall import (
    Statement,
    evidence_prompt,
    is_history_question,
    is_statement,
    rank_statements,
)
from nova.settings import Settings


def row(text, session="old", number=1):
    return Statement(text, session, f"2026-01-{number:02}", f"{session}/{number}")


def session_with(monkeypatch, *rows):
    store = Mock()
    store.user_statements.return_value = list(rows)
    store.retrieve_relevant.return_value = []
    store.user_facts.return_value = {}
    monkeypatch.setattr(chat, "open_memory", lambda: store)
    models = ModelManager(Settings(memory_enabled=True))
    models.chat = Mock()
    models.chat.select_source.return_value = 1
    models.chat.generate.return_value = "ordinary answer"
    return chat.ChatSession(models)


@pytest.mark.parametrize(
    "text",
    [
        "What was the book I was reading?",
        "Where did we meet?",
        "Which part did I play?",
        "Remind me of our last holiday",
        "What was my first job?",
    ],
)
def test_personal_recall_intent(text):
    assert is_history_question(text, False)
    assert not is_statement(text)


@pytest.mark.parametrize(
    "text",
    [
        "How do I improve my schedule?",
        "Should I change my plans?",
        "Explain ocean currents.",
        "What causes eclipses?",
        "Can you help with my assignment?",
    ],
)
def test_ordinary_requests_stay_in_chat(text):
    assert not is_history_question(text, True)


def test_lexical_fallback_and_followup_with_competing_topic(monkeypatch):
    session = session_with(
        monkeypatch,
        row("The festival I worked on was named Willow Fair."),
        row("I designed the printed tickets.", number=2),
        row("I designed our newsletter.", session="another", number=3),
    )
    first = session.respond("What was the name of the festival I was working on?")
    assert "Willow Fair" in first.result
    second = session.respond("Which piece did I design?")
    assert "printed tickets" in second.result
    prompt = session.models.chat.select_source.call_args.args[0]
    assert "Willow Fair" in prompt
    assert prompt.index("printed tickets") < prompt.index("newsletter")
    session.models.chat.generate.assert_not_called()
    session.memory.user_statements.assert_called_once()
    session.memory.store_turn.assert_called_with(
        "Which piece did I design?",
        second.result,
        session_id=session.session_id,
    )
    assert session.history[-2]["content"] == "Which piece did I design?"
    session.reset()
    assert session._topic is None


def test_ambiguous_then_clarified(monkeypatch):
    session = session_with(
        monkeypatch,
        row("I attended a workshop on ceramics in Lisbon."),
        row("I attended a workshop on watercolor in Berlin.", "other"),
    )
    answer = session.respond("Which workshop did I attend?")
    assert answer.needs_followup
    assert "ceramics" in answer.result and "watercolor" in answer.result
    session.models.chat.select_source.assert_not_called()
    answer = session.respond("Where did I attend the ceramics workshop?")
    assert "ceramics" in answer.result and "watercolor" not in answer.result


def test_missing_evidence_requires_clarification(monkeypatch):
    session = session_with(monkeypatch, row("I visited Athens."))
    answer = session.respond("What was my flight number?")
    assert answer.needs_followup and "Athens" not in answer.result
    session.models.chat.generate.assert_not_called()
    session.models.chat.select_source.assert_not_called()


def test_invalid_selection_cannot_inject_an_answer(monkeypatch):
    session = session_with(monkeypatch, row("I volunteered at a shelter."))
    session.models.chat.select_source.return_value = "invented story"
    answer = session.respond("Where did I volunteer?")
    assert answer.needs_followup and "invented" not in answer.result
    assert "shelter" in answer.result


def test_vector_match_can_bridge_vocabulary_and_duplicates():
    old = row("I adopted a beagle.")
    newer = row(old.text, number=2)
    ranked = rank_statements(
        "What breed is my dog?", [old, newer], {old.entry_id: 0.2, newer.entry_id: 0.2}, None, 4
    )
    assert ranked == [newer]


def test_evidence_prompt_respects_budget_and_source_numbers():
    small = row("I planted mint.")
    prompt, sources = evidence_prompt("What did I plant?", None, [row("x" * 9000), small], 750)
    assert len(prompt.encode()) <= 750
    assert sources == [small] and '"source": 1' in prompt


def test_legacy_vectors_cannot_promote_an_assistant_guess(tmp_path, monkeypatch):
    pytest.importorskip("chromadb")
    from agents.chat import memory

    store = memory.ConversationalMemory(tmp_path)
    # Reproduce legacy pair vectors with the wrong question as the nearest hit.
    old = "I published a field guide called River Atlas."
    wrong = "What did I publish?"
    store._collection.add(
        ids=["old", "wrong"],
        embeddings=[[0.0, 1.0], [1.0, 0.0]],
        documents=[f"User: {old}\nNova: Great", f"User: {wrong}\nNova: a cookbook"],
        metadatas=[
            {"session_id": "old", "user_msg": old, "assistant_msg": "Great"},
            {"session_id": "old", "user_msg": wrong, "assistant_msg": "a cookbook"},
        ],
    )
    monkeypatch.setattr(memory, "embed", lambda text: [1.0, 0.0])
    session = session_with(monkeypatch)
    session.memory = store
    answer = session.respond(wrong)
    assert old in answer.result
    assert "cookbook" not in session.models.chat.select_source.call_args.args[0]
    assert store.count() == 3


def test_chat_recall_only_shows_original_user_statement(tmp_path, monkeypatch):
    pytest.importorskip("chromadb")
    from agents.chat import memory

    embed = Mock(return_value=[1.0, 0.0])
    monkeypatch.setattr(memory, "embed", embed)
    store = memory.ConversationalMemory(tmp_path)
    assert store.store_turn("I visited Lima.", "You flew there in May.")
    embed.assert_called_once_with("I visited Lima.")
    block = store.format_context_block(store.retrieve_relevant("Lima"))
    assert "Lima" in block and "May" not in block


def test_related_detail_in_same_exchange_after_restart(tmp_path, monkeypatch):
    pytest.importorskip("chromadb")
    from agents.chat import memory

    # Neither the project nor its contribution clears the semantic cutoff.
    monkeypatch.setattr(memory, "embed", lambda text: [1.0, 0.0] if "?" in text else [0.0, 1.0])
    memory.ConversationalMemory(tmp_path).store_turn(
        "I joined a cleanup expedition in Quito. I organized water deliveries.",
        "You also mapped the route.",
        session_id="expedition",
    )
    session = session_with(monkeypatch)
    session.memory = memory.ConversationalMemory(tmp_path)
    assert "Quito" in session.respond("Which expedition did I join?").result
    assert "water deliveries" in session.respond("What did I organize?").result
    prompt = session.models.chat.select_source.call_args.args[0]
    assert "Quito" in prompt and "mapped" not in prompt


def test_statements_with_embedded_questions():
    from nova.recall import statements_in

    assert statements_in("I visited Oslo. What should I see?") == ["I visited Oslo."]
    assert not statements_in("Do you remember my last trip? Where did we go?")


def test_only_session_evidence_allowed_when_store_is_empty(monkeypatch):
    session = session_with(monkeypatch)
    session.respond("I borrowed a projector.")
    assert "projector" in session.respond("What did I borrow?").result
    session.reset()
    assert session.respond("What did I borrow?").needs_followup


def test_adjacent_paraphrase_without_shared_words():
    topic = row("I joined the lighthouse restoration.")
    detail = row("My responsibility was repairing the roof.", number=2)
    unrelated = row("I planted tomatoes.", session="other")
    ranked = rank_statements("What did I fix?", [topic, detail, unrelated], {}, topic, 4)
    assert ranked == [detail]


def test_debug_counts_do_not_expose_the_source_or_question(monkeypatch, caplog):
    session = session_with(monkeypatch, row("I visited Helsinki."))
    with caplog.at_level("DEBUG", logger="nova.chat"):
        session.respond("Where did I visit?")
    assert "saved_statements=1" in caplog.text and "selected source=1" in caplog.text
    assert "Helsinki" not in caplog.text and "Where did I visit" not in caplog.text
