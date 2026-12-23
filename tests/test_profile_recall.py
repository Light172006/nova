"""Regression tests for explicit facts that lose to irrelevant semantic matches."""
import subprocess
import sys
from unittest.mock import Mock

import pytest

from nova import chat
from nova.identity import stated_fact
from nova.models import ModelError, ModelManager
from nova.settings import Settings


def make_session(monkeypatch, store=None):
    models = ModelManager(Settings(memory_enabled=store is not None))
    models.chat = Mock()
    models.chat.generate.return_value = "model reply"
    if store is not None:
        monkeypatch.setattr(chat, "open_memory", lambda: store)
    return chat.ChatSession(models)


@pytest.mark.parametrize("statement,question,answer", [
    ("my fav thing to do is sleep", "whats my fav thing to do?", "Your favorite thing to do is sleep."),
    ("My favourite activity is long walks.", "What’s my fave thing to do?", "Your favorite thing to do is long walks."),
    ("MY FAV COLOUR IS navy blue", "What's my favorite color?", "Your favorite color is navy blue."),
    ("my favorite programming language is C++", "do you remember my fav programming language?", "Your favorite programming language is C++."),
    ("my favorite movie is Life Is Beautiful", "what is my fav movie?", "Your favorite movie is Life Is Beautiful."),
    ("my preferred editor is VS Code!", "tell me my preferred editor", "Your preferred editor is VS Code."),
])
def test_direct_recall_is_independent_of_model_and_vectors(monkeypatch, statement, question, answer):
    session = make_session(monkeypatch)
    session.respond(statement)
    assert session.respond(question).result == answer
    assert session.history[-2]["content"] == question
    session.models.chat.generate.assert_called_once()
    session.reset()
    assert session.respond(question).result == "model reply"


@pytest.mark.parametrize("text", [
    "my favorite food is pasta?",
    "is my favorite food pasta?",
    "I wonder if my favorite food is pasta",
    "my favorite food is not pasta",
    "my favorite food is probably pasta",
    "my favorite food is pasta and my favorite tea is green tea",
    "your favorite food is pasta",
    "my friend's favorite food is pasta",
    "write a poem about how my favorite food is pasta",
    "whats my fav thing to do?",
])
def test_ambiguous_or_indirect_text_is_not_a_statement(text):
    assert stated_fact(text) is None


def test_corrections_keep_separate_categories_and_survive_lazy_load(monkeypatch):
    store = Mock()
    store.user_facts.return_value = {"favorite tea": "mint", "name": "Sam"}
    store.retrieve_relevant.return_value = []
    store.store_turn.side_effect = RuntimeError("failed to save")
    session = make_session(monkeypatch, store)
    session.respond("my fav tea is jasmine")
    assert session.respond("whats my name").result == "Your name is Sam."
    assert session.respond("what is my favorite tea?").result == "Your favorite tea is jasmine."
    session.respond("Actually, my favourite tea is now Earl Grey.")
    assert session.respond("what is my fav tea?").result == "Your favorite tea is Earl Grey."
    assert session.respond("what is my favorite coffee?").result == "model reply"
    store.user_facts.assert_called_once()
    assert session.respond("how should I prepare my favorite tea?").result == "model reply"


def test_failed_exchange_does_not_replace_known_fact(monkeypatch):
    session = make_session(monkeypatch)
    session.respond("my favorite sport is cricket")
    session.models.chat.generate.side_effect = ModelError("unavailable")
    assert session.respond("my favorite sport is tennis").status == "error"
    assert session.respond("what is my fav sport?").result == "Your favorite sport is cricket."


def test_existing_store_across_processes_with_bad_answer_ranked_first(tmp_path):
    pytest.importorskip("chromadb")
    code = """
import sys
from unittest.mock import Mock
from agents.chat import memory
from nova import chat
from nova.models import ModelManager
from nova.settings import Settings

# Simulate the old wrong answer being a better vector match than the fact.
memory.embed = lambda text: [1., 0.] if "whats my fav" in text else [0., 1.]
store = memory.ConversationalMemory(sys.argv[1])
chat.open_memory = lambda: store
models = ModelManager(Settings(memory_enabled=True))
models.chat = Mock()
models.chat.generate.return_value = "Sleep is essential for rejuvenation."
session = chat.ChatSession(models)
question = "whats my fav thing to do?"
if sys.argv[2] == "seed":
    assert store.store_turn("my favorite activity is hiking", "OK")
    assert session.respond("my fav thing to do is sleep").status == "success"
    assert store.store_turn(question, "What's something you enjoy doing?")
    assert store.store_turn("hello", "My favorite thing to do is skiing.")
elif sys.argv[2] == "read":
    hits = store.retrieve_relevant(question, max_distance=0.55)
    assert len(hits) == 1 and "enjoy doing" in hits[0].text
    assert session.respond(question).result == "Your favorite thing to do is sleep."
    models.chat.generate.assert_not_called()
    assert store.count() == 5
    assert session.respond("my favourite activity is swimming").status == "success"
else:
    assert session.respond(question).result == "Your favorite thing to do is swimming."
    models.chat.generate.assert_not_called()
"""
    for phase in ("seed", "read", "corrected"):
        subprocess.run([sys.executable, "-c", code, str(tmp_path), phase], check=True, timeout=60)
