"""Loaded only by a disposable copied worker. All I/O targets are synthetic loopback peers."""

import ipaddress
import json
import os
from pathlib import Path
import select
import socket
import struct
from threading import Lock
from time import perf_counter_ns

import httpx

from desktop.worker import runtime as wire
from nova import outbound, session
from nova.authorization import Decision, Rejected
from nova.orchestrator import reply
from nova.turn import current


CONFIG = Path("m05-case.json")
TRACE = Path("m05-worker.jsonl")
case = None
cancel_id = None
trace_lock = Lock()


def mark(event, **fields):
    row = json.dumps(dict(case=case, event=event, ns=perf_counter_ns(), **fields)) + "\n"
    with trace_lock, TRACE.open("a", encoding="utf-8") as file:
        file.write(row)


def resolve(port, cooperative):
    """Send a real DNS A query over Winsock to a dedicated local UDP peer."""
    label = b"m05-nova-fixture"
    query = (struct.pack("!6H", 0x2818, 0x0100, 1, 0, 0, 0) + bytes([len(label)]) + label
             + b"\x07invalid\x00" + struct.pack("!2H", 1, 1))
    with socket.socket(type=socket.SOCK_DGRAM) as sock:
        sock.connect(("127.0.0.1", port))
        sock.send(query)
        mark("dns_query_sent")
        if cooperative:
            assert current.get().stopped.wait(2)
        else:
            assert not select.select([sock], [], [], 0.8)[0]
    mark("dns_closed")


def connect(port, cooperative):
    with socket.socket() as sock:
        sock.setblocking(False)
        assert sock.connect_ex(("127.0.0.1", port)) == 10035  # WSAEWOULDBLOCK
        assert not any(select.select([], [sock], [sock], 0.02))
        mark("connect_pending")
        if cooperative:
            assert current.get().stopped.wait(2)
        else:
            assert not any(select.select([], [sock], [sock], 0.8))
    mark("connect_closed")


class ObservedBody(httpx.SyncByteStream):
    def __init__(self, stream):
        self.stream = stream

    def __iter__(self):
        try:
            yield from self.stream
        finally:
            mark("body_read_returned")

    def close(self):
        self.stream.close()


class FixtureTransport(httpx.HTTPTransport):
    def __init__(self, port):
        super().__init__(trust_env=False, retries=0)
        self.port = port

    def handle_request(self, request):
        if case.startswith("connect"):
            connect(self.port, case == "connect-cancel")
            raise httpx.ConnectTimeout("Disposable connect was closed")
        # The approved provider envelope never leaves the fixture machine.
        local = httpx.Request(request.method, f"http://127.0.0.1:{self.port}/fixture",
                              content=b"synthetic fixture only" if request.method == "POST" else None,
                              extensions={"timeout": {"connect": 0.8, "read": 0.8, "write": 0.8, "pool": 0.8}})
        try:
            response = super().handle_request(local)
            if case == "body":
                response.stream = ObservedBody(response.stream)
            return response
        finally:
            mark("read_returned")


def install():
    from . import m05_offline_guard

    m05_offline_guard.install()

    original_session, original_write = session.desktop_session, wire.write
    original_control, original_finish = wire.Runtime.control, wire.Runtime.finish

    def control(self, record):
        global cancel_id
        if record["name"] == "turn.cancel":
            cancel_id = record["id"]
            mark("worker_cancel_received")
        return original_control(self, record)

    def write(stream, record):
        original_write(stream, record)
        if cancel_id and record.get("requestId") == cancel_id:
            mark("worker_ack_written", accepted=record["name"] == "accepted")
        if case and record["name"] == "turn.ended":
            mark("terminal_frame_written", **record["payload"])

    def finish(self, result):
        if case:
            mark("finish", history_count=len(self.controller.runtime.session.history),
                 committed=self.turn._committed, disclosed=self.turn.disclosed,
                 pending=self.controller.runtime.authorization.pending is not None)
        original_finish(self, result)

    def desktop_session(settings, review, *, synthetic=False):
        assert synthetic
        controller = original_session(settings, review, synthetic=True)
        core = controller.runtime
        core.session.models.settings = core.session.models.settings.model_copy(update={"allow_web": True, "allow_cloud": True})
        os.environ["TAVILY_API_KEY"] = "synthetic-m05-fixture-key"
        runtime = review.__self__

        def authorize(proposal):
            # Trusted fixture decision only. No renderer command can approve this.
            assert proposal.preview.capability == "outbound"
            with runtime.changed:
                runtime.phase_event("executing", "execution")
            mark("fixture_authorized")
            return Decision.APPROVE

        def research(_, flow):
            plan = json.loads(CONFIG.read_text(encoding="utf-8"))
            port = plan["port"]
            outbound._http_transport = lambda: FixtureTransport(port)

            def lookup(_, begin_dns):
                begin_dns()
                resolve(port, case == "dns-cancel")
                return ipaddress.ip_address("192.0.2.1")

            if case.startswith("dns"):
                outbound._public_address = lookup
            try:
                if case == "sdk":
                    from agents.web.tools.search import search_web

                    try:
                        with flow.activate():
                            search_web("Synthetic fixture query")
                    finally:
                        mark("sdk_returned")
                else:
                    dns = case.startswith("dns")
                    provider = "page" if dns else "wikipedia"
                    destination = "https://m05-nova-fixture.invalid/" if dns else outbound.WIKIPEDIA
                    with flow.request(provider, "Synthetic interruption"):
                        outbound.send(httpx.Request("GET", destination), provider)
            finally:
                try:
                    with flow.request("wikipedia", "Synthetic follow-up"):
                        mark("unexpected_followup")
                except Rejected:
                    mark("followup_refused")
            return reply("Synthetic fixture result")

        original_respond = core.respond

        def respond(text):
            global case
            assert text.startswith("/chat ")
            case = json.loads(CONFIG.read_text(encoding="utf-8"))["case"]
            return original_respond("/web Synthetic fixture request")

        core._review_disclosure = authorize
        core._research = research
        core.respond = respond
        return controller

    wire.Runtime.control, wire.Runtime.finish, wire.write = control, finish, write
    session.desktop_session = desktop_session
