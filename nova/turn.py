"""Cooperative checkpoints shared by synchronous workflows and their copied contexts."""

from contextvars import ContextVar
from threading import Event, Lock


class Interrupted(Exception):
    pass


class Turn:
    def __init__(self, *, on_generation=None, on_text=None):
        self.stopped = Event()
        self._lock = Lock()
        self._committed = False
        self.disclosed = False
        self.effect = None
        self.on_generation = on_generation
        self.on_text = on_text

    def cancel(self) -> bool:
        with self._lock:
            if self._committed or self.stopped.is_set():
                return False
            self.stopped.set()
            return True

    def check(self):
        if self.stopped.is_set():
            raise Interrupted

    def commit(self):
        # This is the point of no return. Never hold a lock across persistence.
        with self._lock:
            self.check()
            self._committed = True


current: ContextVar[Turn | None] = ContextVar("active_turn", default=None)
# Installed only around ordinary conversation generation, never draft or tool calls.
answer_text = ContextVar("answer_text", default=None)


def checkpoint():
    if turn := current.get():
        turn.check()
