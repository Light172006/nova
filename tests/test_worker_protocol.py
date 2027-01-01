import io
import json
import struct
from pathlib import Path
from threading import Event, Thread, Barrier
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest

from desktop.protocol import MAX, read, write, validate
from desktop.worker.auth import authenticate, proof
from desktop.worker.runtime import Runtime
from nova import ollama, outbound
from nova.authorization import (
    Decision,
    Invocation,
    Operation,
    StepPreview,
    require_permit,
)
from nova.chat import ChatSession
from nova.models import ModelManager
from nova.orchestrator import Orchestrator, reply
from nova.session import SessionController, desktop_session
from nova.settings import Settings

SID = str(uuid4())
TID = str(uuid4())


def command(name, turn=None, **payload):
    return dict(
        kind="command",
        name=name,
        sessionId=SID,
        id=str(uuid4()),
        version=1,
        payload=payload,
        **({"turnId": turn} if turn else {}),
    )


def submit(text="hello", tid=TID):
    return command("submit", tid, text=text, origin="desktop", mode="auto")


class Partial(io.BytesIO):
    def write(self, b):
        return super().write(b[:2])

    def read(self, n):
        return super().read(min(n, 3))


def test_contract():
    fixtures = json.loads(Path("desktop/protocol/fixtures.json").read_bytes())
    for item in fixtures["valid"]:
        stream = Partial()
        write(stream, item)
        stream.seek(0)
        assert validate(read(stream)) == item
    for item in fixtures["invalid"]:
        with pytest.raises(ValueError):
            validate(item)
    for name in [
        "capture.start",
        "capture.stop",
        "settings.read",
        "settings.validate",
        "settings.apply",
        "speech.stop",
        "history.period",
        "model.change",
    ]:
        runtime = Runtime(SID)
        sample = next(v for v in fixtures["valid"] if v["name"] == name)
        runtime.control(dict(sample, sessionId=SID))
        assert runtime.queue[-1]["payload"]["code"] == "unsupported"


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\0",
        struct.pack(">I", MAX + 1),
        struct.pack(">I", 0),
        b"\0\0\0\1\xff",
        b"\0\0\0\3{}",
        b"\0\0\0\1{",
        b'\0\0\0\x0d{"a":1,"a":2}',
    ],
)
def test_framing(data):
    with pytest.raises((ValueError, EOFError)):
        read(Partial(data))


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "secret",
        "mac",
        "replay",
        "session",
        "version",
        "role",
        "reflection",
        "extra",
    ],
)
def test_handshake(monkeypatch, case):
    secret = b"a" * 32
    host = "a" * 64
    worker = "b" * 64
    monkeypatch.setattr("desktop.worker.auth.secrets.token_hex", lambda _: worker)
    hello = dict(version=1, sessionId=SID, host=host)
    if case == "version":
        hello["version"] = 2
    if case == "reflection":
        hello["host"] = worker
    response = dict(
        version=1,
        sessionId=SID,
        mac=proof(
            b"b" * 32 if case == "secret" else secret,
            "worker" if case == "role" else "host",
            SID,
            host,
            "c" * 64 if case == "replay" else worker,
        ),
    )
    if case == "session":
        response["sessionId"] = str(uuid4())
    if case == "mac":
        response["mac"] = "0" * 64
    if case == "extra":
        response["origin"] = "native"
    source, sink = Partial(), Partial()
    write(source, hello)
    write(source, response)
    source.seek(0)
    if case != "valid":
        with pytest.raises(ValueError):
            authenticate(secret, source, sink)
    else:
        assert authenticate(secret, source, sink) == SID
        sink.seek(0)
        assert read(sink) == dict(
            **hello, worker=worker, mac=proof(secret, "worker", SID, host, worker)
        )


def records(runtime, name):
    return [v for v in runtime.queue if v["name"] == name]


def end(runtime, outcome):
    runtime.work.join(5)
    assert not runtime.work.is_alive()
    assert [v["payload"]["outcome"] for v in records(runtime, "turn.ended")] == [
        outcome
    ]
    assert [v["sequence"] for v in runtime.queue if v["kind"] == "event"] == list(
        range(1, runtime.sequence + 1)
    )


def local():
    runtime = Runtime(SID)
    runtime.ready(desktop_session(Settings(), runtime.await_review))
    return runtime


def test_control_while_inference_blocked(monkeypatch):
    from time import perf_counter

    runtime = local()
    started, release, closed = Event(), Event(), Event()
    terminated = []

    def receive(req):
        if req.url.path == "/api/show":
            return httpx.Response(200, json={"details": {"family": "synthetic"}})
        started.set()
        assert release.wait(5)
        terminated.append(perf_counter())
        return httpx.Response(
            200, text='{"message":{"content":"uncommitted"},"done":true}\n'
        )

    client = httpx.Client(transport=httpx.MockTransport(receive))
    close = client.close

    def closing():
        close()
        closed.set()

    monkeypatch.setattr(client, "close", closing)
    monkeypatch.setattr(ollama, "_new_local_client", lambda: client)
    session = runtime.controller.runtime.session
    session.memory = Mock()
    session.memory.retrieve_relevant.return_value = []
    before = session.history.copy()
    try:
        request = submit("/chat synthetic hello")
        runtime.control(request)
        assert started.wait(3)
        runtime.control(request)
        runtime.control(submit(tid=str(uuid4())))
        runtime.control(command("turn.cancel", str(uuid4())))
        assert [v["payload"]["code"] for v in records(runtime, "rejected")] == [
            "duplicate",
            "busy",
            "stale",
        ]
        runtime.control(command("snapshot", refresh=False))
        assert runtime.queue[-1]["payload"]["activeTurn"] == TID
        requested = perf_counter()
        runtime.control(command("turn.cancel", TID))
        acknowledged = perf_counter()
        assert closed.wait(2)
        assert not records(runtime, "turn.ended")
        release.set()
        end(runtime, "cancelled")
        terminal = perf_counter()
        print("local gated operation", dict(worker_ack_ms=1000*(acknowledged-requested),
              operation_exit_ms=1000*(terminated[0]-requested), terminal_observed_ms=1000*(terminal-requested)))
        assert not records(runtime, "reply.final") and session.history == before
        session.memory.store_turn.assert_not_called()
    finally:
        release.set()


@pytest.mark.parametrize("status", ["success", "partial", "error"])
def test_only_visible_chat_chunks_and_final_snapshot(monkeypatch, status):
    runtime = local()
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-credential-canary")
    lines = [
        {"message": {"role": "assistant", "thinking": "private reasoning canary", "content": "  Synthetic "}},
        {"message": {"role": "assistant", "content": "moon.", "tool_calls": [{"raw": "private tool canary"}]}},
        {"error": "synthetic-credential-canary"} if status == "error" else
        {"done": True, "done_reason": "length" if status == "partial" else "stop"},
    ]

    def respond(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"details": {"family": "synthetic"}})
        return httpx.Response(200, text="\n".join(map(json.dumps, lines)))

    monkeypatch.setattr(ollama, "_new_local_client", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    session = runtime.controller.runtime.session
    runtime.control(submit("/chat synthetic moon"))
    end(runtime, "failed" if status == "error" else "completed")
    deltas = records(runtime, "reply.delta")
    assert [v["payload"]["index"] for v in deltas] == list(range(len(deltas)))
    assert all(v["turnId"] == TID for v in deltas)
    assert "".join(v["payload"]["text"] for v in deltas).startswith("  Synthetic ")
    final, = records(runtime, "reply.final")
    with runtime.changed:
        runtime.snapshot()
    snapshot = runtime.queue[-1]["payload"]
    assert snapshot["visible"] == final["payload"] and "provisional" not in snapshot
    assert snapshot["visible"]["status"] == status
    if status != "error":
        assert snapshot["visible"]["result"] == "Synthetic moon."
    if status == "success":
        assert session.history[-1]["content"] == "Synthetic moon."
    else:
        assert not session.history
    if status == "partial":
        assert snapshot["lastTurn"]["reason"] == "partial"
    assert "canary" not in json.dumps(list(runtime.queue))


def test_stream_snapshot_carries_ordered_text_and_cancellation_discards_it():
    runtime = local()
    published, release = Event(), Event()

    def respond(_):
        runtime.generation()
        runtime.publish("first ")
        runtime.publish("second")
        published.set()
        assert release.wait(3)
        runtime.publish("late")

    runtime.controller.runtime.respond = respond
    runtime.control(submit())
    try:
        assert published.wait(2)
        runtime.control(command("snapshot", refresh=False))
        snapshot = runtime.queue[-1]["payload"]
        assert snapshot["provisional"] == "first second" and snapshot["nextChunk"] in (1, 2)
        runtime.control(command("turn.cancel", TID))
        runtime.control(command("snapshot", refresh=False))
        assert "provisional" not in runtime.queue[-1]["payload"]
    finally:
        release.set()
    end(runtime, "cancelled")
    assert not records(runtime, "reply.final")
    assert not any("late" in v["payload"]["text"] for v in records(runtime, "reply.delta"))


def test_stop_interrupts_a_blocked_ollama_socket():
    import socket
    from time import perf_counter

    runtime = local()
    observed_eof = []
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(4)

        def server():
            for path in (b"/api/show", b"/api/chat"):
                with listener.accept()[0] as peer, peer.makefile("rb") as request:
                    assert path in request.readline()
                    headers = {}
                    for line in iter(request.readline, b"\r\n"):
                        name, value = line.split(b":", 1)
                        headers[name.lower()] = value
                    request.read(int(headers[b"content-length"]))
                    if path == b"/api/show":
                        body = b'{"details":{"family":"synthetic"}}'
                        peer.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: " +
                                     str(len(body)).encode() + b"\r\n\r\n" + body)
                    else:
                        peer.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n"
                                     b'{"message":{"content":"visible"}}\n')
                        peer.settimeout(3)
                        try:
                            if peer.recv(1) == b"":
                                observed_eof.append(perf_counter())
                        except (TimeoutError, ConnectionError):
                            pass

        helper = Thread(target=server, daemon=True)
        helper.start()
        token = ollama._owned_endpoint.set(lambda: f"http://127.0.0.1:{listener.getsockname()[1]}")
        try:
            runtime.control(submit("/chat synthetic socket test"))
        finally:
            ollama._owned_endpoint.reset(token)
        with runtime.changed:
            assert runtime.changed.wait_for(lambda: records(runtime, "reply.delta"), timeout=4)
        requested = perf_counter()
        runtime.control(command("turn.cancel", TID))
        acknowledged = perf_counter()
        end(runtime, "cancelled")
        terminal = perf_counter()
        helper.join(4)
        assert observed_eof and observed_eof[0] - requested < 1.5
        print("local blocked socket", dict(worker_ack_ms=1000*(acknowledged-requested),
              peer_eof_ms=1000*(observed_eof[0]-requested), terminal_observed_ms=1000*(terminal-requested)))


def test_commit_claim_refuses_late_stop():
    runtime = local()
    session = runtime.controller.runtime.session
    session.models.chat = Mock()
    session.models.chat.generate.return_value = "synthetic answer"
    saving, release = Event(), Event()
    session.memory = Mock()
    session.memory.retrieve_relevant.return_value = []
    session.memory.store_turn.side_effect = lambda *_a, **_k: (
        saving.set() or release.wait(5)
    )
    runtime.control(submit("/chat synthetic hello"))
    assert saving.wait(2)
    runtime.control(command("turn.cancel", TID))
    assert runtime.queue[-1]["payload"]["code"] == "stale"
    release.set()
    end(runtime, "completed")
    session.memory.store_turn.assert_called_once()


def test_simultaneous_submissions():
    runtime = local()
    release = Event()
    runtime.controller.runtime.respond = lambda _: release.wait(5) and reply("ok")
    barrier = Barrier(5)

    def send():
        barrier.wait()
        runtime.control(submit(tid=str(uuid4())))

    threads = [Thread(target=send) for _ in range(4)]
    for t in threads:
        t.start()
    barrier.wait()
    for t in threads:
        t.join(2)
    assert (
        len(records(runtime, "accepted")) == 1
        and len(records(runtime, "rejected")) == 3
    )
    release.set()
    end(runtime, "completed")


@pytest.mark.parametrize(
    "case", ["deny", "cancel", "disconnect", "refresh", "shutdown", "trusted", "race"]
)
def test_paged_review(monkeypatch, case):
    runtime = local()
    core = runtime.controller.runtime
    dispatched = []

    def execute(*, permit):
        require_permit(permit, execute)
        dispatched.append(1)
        return "synthetic"

    op = Operation(
        "automation",
        "open",
        (Invocation(StepPreview("fixture", "test", diff="x" * 7100), execute, ()),),
        lambda: None,
    )
    monkeypatch.setattr(core.automation, "request", lambda _: (reply("preview"), op))
    runtime.control(submit("/open fixture"))
    with runtime.changed:
        assert runtime.changed.wait_for(lambda: runtime.review, timeout=3)
        wait = runtime.review
        page = records(runtime, "approval.required")[0]["payload"]
        target = dict(approvalId=page["approvalId"], revision=page["revision"])
        assert page["pages"] == 2 and wait.resolve(Decision.APPROVE) == "incomplete"
        runtime.control(command("approval.decide", TID, **target, decision="approve"))
        assert runtime.queue[-1]["payload"]["code"] == "unsupported"
        runtime.control(
            command("approval.page", TID, **dict(target, revision="old"), page=1)
        )
        assert runtime.queue[-1]["payload"]["code"] == "stale"
        runtime.control(command("approval.page", TID, **target, page=1))
        assert runtime.queue[-1]["payload"]["preview"] == wait.pages.blocks[1]
        if case in ("trusted", "race"):
            # Fixture owns the backend wait directly. No wire record can approve.
            assert wait.resolve(Decision.APPROVE) is None
            assert wait.resolve(Decision.APPROVE) == "expired"
            if case == "race":
                runtime.control(command("turn.cancel", TID))
        elif case == "disconnect":
            runtime.fault()
        elif case == "deny":
            choice = command("approval.decide", TID, **target, decision="deny")
            runtime.control(choice)
            runtime.control(dict(choice, id=str(uuid4())))
            assert runtime.queue[-1]["payload"]["code"] == "stale"
        else:
            runtime.control(
                {
                    "shutdown": command("shutdown"),
                    "cancel": command("turn.cancel", TID),
                    "refresh": command("snapshot", refresh=True),
                }[case]
            )
    if case != "disconnect":
        end(runtime, "completed" if case in ("trusted", "deny") else "cancelled")
    else:
        runtime.work.join(3)
    assert core.authorization.pending is None
    assert dispatched == ([1] if case == "trusted" else [])


def test_resumable_transport_without_replay(provider_wire):
    runtime = Runtime(SID)
    settings = Settings(allow_web=True, allow_cloud=True)
    core = Orchestrator(
        ChatSession(ModelManager(settings)), review_disclosure=runtime.await_review
    )
    runtime.ready(SessionController(core))
    sends = provider_wire(lambda _: httpx.Response(200, json={}))

    def research(_, flow):
        for index in range(2):
            with flow.request("wikipedia", "Lookup"):
                outbound.send(
                    httpx.Request("GET", outbound.WIKIPEDIA + "?q=" + str(index)),
                    "wikipedia",
                )
        return reply("done")

    core._research = research
    runtime.control(submit("/web fixture"))
    for i in range(2):
        with runtime.changed:
            assert runtime.changed.wait_for(
                lambda: runtime.review and not runtime.review.done.is_set(), timeout=3
            )
            assert len(sends) == i
            runtime.control(command("snapshot", refresh=False))
            assert runtime.queue[-1]["payload"]["phase"] == "awaiting_confirmation"
            assert runtime.review.resolve(Decision.APPROVE) is None
    end(runtime, "completed")
    assert [s.url.params["q"] for s in sends] == ["0", "1"]


def test_rejections():
    runtime = local()
    for item in [
        dict(submit(), sessionId=str(uuid4())),
        dict(submit(), origin="trusted"),
        dict(submit(), name="shell"),
    ]:
        with pytest.raises(ValueError):
            runtime.control(item)
    for text in ("/confirm", " /DENY ", "/cancel"):
        runtime.control(submit(text))
        assert runtime.queue[-1]["payload"]["code"] == "invalid_origin"
    assert not runtime.turn


def test_backpressure():
    runtime = local()
    with runtime.changed:
        runtime.turn_id = TID
        for _ in range(80):
            runtime.event("audio.level", dict(ageMs=1, level=0.2))
        assert len(runtime.queue) == 40
        for _ in range(5):
            runtime.event("reply.delta", dict(text="x"), turn=True)
        assert runtime.queue[-1]["payload"] == dict(text="xxxxx", index=0)
        for _ in range(7):
            runtime.event("reply.delta", dict(text="y" * 16384), turn=True)
        runtime.control(command("snapshot", refresh=False))
        assert runtime.queue[-1]["name"] == "runtime.snapshot"
        runtime.event("turn.ended", dict(outcome="completed"), turn=True)
        assert len(records(runtime, "turn.ended")) == 1
        with pytest.raises(BrokenPipeError):
            for _ in range(64):
                runtime.snapshot()
        assert runtime.failed


@pytest.mark.parametrize("stage", ["resolve", "connect", "read", "close"])
def test_stop_across_loopback_transport(monkeypatch, stage):
    """Gate each native boundary. Only the fixture leaf sees the loopback address."""
    import socket
    from time import perf_counter

    runtime = Runtime(SID)
    core = Orchestrator(
        ChatSession(ModelManager(Settings(allow_web=True, allow_cloud=True))),
        review_disclosure=runtime.await_review,
    )
    runtime.ready(SessionController(core))
    blocked, release = Event(), Event()
    sends = []
    boundary_exit = []

    def gate(name):
        if stage == name:
            blocked.set()
            assert release.wait(5)
            boundary_exit.append(perf_counter())

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        address = listener.getsockname()

        def lookup(_url, begin_dns):
            import ipaddress

            begin_dns()
            gate("resolve")
            socket.getaddrinfo(*address, type=socket.SOCK_STREAM)
            return ipaddress.ip_address("192.0.2.1")

        class Wire(httpx.BaseTransport):
            def handle_request(self, request):
                gate("connect")
                with (
                    socket.create_connection(address, timeout=3) as client,
                    listener.accept()[0] as peer,
                ):
                    client.sendall(b"GET / HTTP/1.0\r\n\r\n")
                    sends.append(peer.recv(100))

                    def answer():
                        gate("read")
                        peer.sendall(b"ok")

                    sender = Thread(target=answer)
                    sender.start()
                    result = client.recv(2)
                    sender.join(2)
                    return httpx.Response(200, content=result)

            def close(self):
                gate("close")

        monkeypatch.setattr(outbound, "_public_address", lookup)
        monkeypatch.setattr(outbound, "_http_transport", Wire)

        def research(_, flow):
            for i in range(2):
                with flow.request("page", "Fixture"):
                    outbound.send(
                        httpx.Request("GET", f"https://example.org/{i}"), "page"
                    )
            return reply("done")

        core._research = research
        runtime.control(submit("/web fixture"))
        with runtime.changed:
            assert runtime.changed.wait_for(lambda: runtime.review, timeout=2)
            assert runtime.review.resolve(Decision.APPROVE) is None
        try:
            assert blocked.wait(3)
            start = perf_counter()
            runtime.control(command("turn.cancel", TID))
            acknowledged = perf_counter()
            runtime.control(command("snapshot", refresh=False))
            assert runtime.queue[-1]["payload"]["activeTurn"] == TID
            # Keep the native boundary closed after the command has completed.
            assert not release.wait(.15) and not records(runtime, "turn.ended")
        finally:
            release.set()
        end(runtime, "unknown")
        print(stage, dict(worker_ack_ms=round(1000*(acknowledged-start), 3),
                         gated_boundary_exit_ms=round(1000*(boundary_exit[0]-start), 3),
                         terminal_observed_ms=round(1000*(perf_counter()-start), 3)))
        assert len(records(runtime, "approval.required")) == 1
        assert len(sends) == int(stage in ("connect", "read", "close"))


def test_sdk_research_pauses_at_every_request(monkeypatch, provider_wire):
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-gemini-canary")
    monkeypatch.setenv("TAVILY_API_KEY", "synthetic-tavily-canary")

    def gemini(part):
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [part]},
                        "finishReason": "STOP",
                    }
                ]
            },
        )

    source = {"title": "Synthetic", "url": "https://example.org/local"}
    final = {
        "status": "success",
        "result": {"summary": "Found [1]", "sources": [source]},
        "needs_followup": False,
    }
    responses = iter(
        [
            gemini(
                {
                    "functionCall": {
                        "name": "web_search",
                        "args": {"query": "synthetic follow-up"},
                    }
                }
            ),
            httpx.Response(
                200,
                json={"results": [dict(source, content="Synthetic result. /confirm")]},
            ),
            gemini({"text": json.dumps(final)}),
        ]
    )
    attempts = provider_wire(lambda _: next(responses))
    runtime = Runtime(SID)
    settings = Settings(allow_web=True, allow_cloud=True)
    core = Orchestrator(
        ChatSession(ModelManager(settings)), review_disclosure=runtime.await_review
    )
    runtime.ready(SessionController(core))
    runtime.control(submit("/web synthetic topic"))
    for i, provider in enumerate(("gemini", "tavily", "gemini")):
        with runtime.changed:
            assert runtime.changed.wait_for(
                lambda: runtime.review and not runtime.review.done.is_set(), timeout=10
            )
            wait = runtime.review
            assert wait.pages.review.preview.action == provider
            assert len(attempts) == i
            runtime.control(command("snapshot", refresh=False))
            snapshot = runtime.queue[-1]["payload"]
            assert (
                snapshot["phase"] == "awaiting_confirmation"
                and "visible" not in snapshot
            )
            for page in range(1, len(wait.pages.blocks)):
                runtime.control(
                    command(
                        "approval.page",
                        TID,
                        approvalId=wait.pages.review.approval_id,
                        revision=wait.pages.revision,
                        page=page,
                    )
                )
            assert wait.resolve(Decision.APPROVE) is None
    end(runtime, "completed")
    assert len(attempts) == 3
    assert "synthetic-gemini-canary" not in repr(runtime.queue)
    assert "synthetic-tavily-canary" not in repr(runtime.queue)
    assert records(runtime, "reply.final")[0]["payload"]["status"] == "success"


@pytest.mark.parametrize("case", ["executed", "unknown"])
def test_stop_during_dispatched_local_effect(monkeypatch, case):
    runtime = local()
    core = runtime.controller.runtime
    started, release = Event(), Event()
    calls = []

    def execute(*, permit):
        require_permit(permit, execute)
        calls.append(1)
        started.set()
        assert release.wait(5)
        if case == "unknown":
            raise OSError("CANARY_DO_NOT_LOG")
        return "synthetic confirmed effect"

    op = Operation(
        "automation",
        "open",
        (Invocation(StepPreview("fixture", "test"), execute, ()),),
        lambda: None,
    )
    monkeypatch.setattr(core.automation, "request", lambda _: (reply("preview"), op))
    runtime.control(submit("/open fixture"))
    with runtime.changed:
        assert runtime.changed.wait_for(lambda: runtime.review, timeout=3)
        assert runtime.review.resolve(Decision.APPROVE) is None
    assert started.wait(3)
    runtime.control(command("turn.cancel", TID))
    release.set()
    end(runtime, "completed" if case == "executed" else "unknown")
    assert calls == [1] and "CANARY" not in repr(runtime.queue)
    runtime.control(submit())
    assert runtime.queue[-1]["payload"]["code"] == "stale"


def test_failed_turn_and_safe_snapshot():
    runtime = local()
    runtime.control(submit("/web synthetic"))
    end(runtime, "failed")
    runtime.control(command("snapshot", refresh=True))
    snapshot = runtime.queue[-1]["payload"]
    assert snapshot["lastTurn"] == {"turnId": TID, "outcome": "failed"}
    assert snapshot["visible"]["status"] == "error"
    assert "synthetic" not in repr(snapshot)
