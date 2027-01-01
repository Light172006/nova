"""Inert model used only in the native Rust integration test."""

import sys
from contextlib import ExitStack
from desktop.worker.auth import connect
from desktop.worker.runtime import Runtime
from nova.settings import Settings
from nova.session import desktop_session
from nova.turn import current


def initialize(runtime):
    controller = desktop_session(Settings(), runtime.await_review)

    class Blocked:
        def generate(self, _):
            with runtime.changed:
                runtime.phase_event("thinking", "generation")
            assert current.get().stopped.wait(5)
            return "CANARY_CANCELLED"

    controller.runtime.session.models.chat = Blocked()
    return controller


with ExitStack() as stack:
    session, reader, writer = connect(stack, sys.argv[1:])
    runtime = Runtime(session)
    runtime.serve(reader, writer, initialize)
    assert runtime.controller.runtime.session.history == []
