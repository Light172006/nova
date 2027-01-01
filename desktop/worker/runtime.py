"""Authenticated worker. The reader never runs application or provider code."""

from collections import deque
from contextvars import copy_context
from datetime import datetime, timezone
from threading import Condition, Thread
from time import monotonic
from uuid import uuid4

from desktop.protocol import SPEC, matches, read, validate, write
from nova.authorization import Decision
from nova.ollama import ModelError
from nova.session import Origin, ReviewWait
from nova.turn import Interrupted, Turn


CHUNK_BYTES = SPEC["limits"]["chunk"]
ANSWER_BYTES = SPEC["limits"]["text"]
DELTA_INTERVAL = 0.04


def utc(seconds=None):
    stamp = (
        datetime.now(timezone.utc)
        if seconds is None
        else datetime.fromtimestamp(seconds, timezone.utc)
    )
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


def launch(fn, *args):
    thread = Thread(target=copy_context().run, args=(fn, *args), daemon=True)
    thread.start()
    return thread


class Runtime:
    """State and queue updates are serialized. No I/O under the condition."""

    def __init__(self, session):
        self.session = session
        self.changed = Condition()
        self.queue = deque()
        self.seen = deque(maxlen=1024)
        self.turn_ids = deque(maxlen=1024)
        self.sequence = 0
        self.phase = "booting"
        self.stage = None
        self.controller = None
        self.turn = None
        self.turn_id = None
        self.review = None
        self.visible = None
        self.last = None
        self.closing = False
        self.failed = False
        self.chunk = 0
        self.provisional = bytearray()
        self.sent_bytes = 0
        self.flush_at = 0.0
        self.work = None

    def stop_turn(self):
        if self.turn:
            if self.turn.cancel():
                self.discard_provisional()
        if self.review:
            self.review.done.set()
            self.review = None

    def fault(self):
        with self.changed:
            self.stop_turn()
            self.failed = True
            self.changed.notify_all()

    def enqueue(self, record):
        if self.failed or len(self.queue) >= 64:
            self.fault()
            raise BrokenPipeError
        self.queue.append(
            validate(dict(version=1, sessionId=self.session, id=str(uuid4()), **record))
        )
        self.changed.notify()

    def event(self, name, payload, *, turn=False):
        if len(self.queue) >= 40 and name in ("metrics.sample", "audio.level"):
            return
        if name == "reply.delta":
            if len(self.queue) >= 40 and self.queue[-1]["name"] == name:
                previous = self.queue[-1]["payload"]
                merged = previous["text"] + payload["text"]
                if len(merged.encode()) <= CHUNK_BYTES:
                    previous["text"] = merged
                    return
            if len(self.queue) >= 48:
                self.fault()
                raise BrokenPipeError
            payload = dict(index=self.chunk, text=payload["text"])
            self.chunk += 1
        self.sequence += 1
        self.enqueue(
            dict(
                kind="event",
                name=name,
                sequence=self.sequence,
                utc=utc(),
                payload=payload,
                **({"turnId": self.turn_id} if turn else {}),
            )
        )

    def snapshot(self):
        self.flush_deltas()
        data = dict(
            phase=self.phase,
            capabilities=["snapshot", "shutdown"],
            revision="v1",
            lastSequence=self.sequence + 1,
        )
        if self.controller and not self.closing:
            data["capabilities"] += ["submit", "turn.cancel"]
        if self.turn:
            data["activeTurn"] = self.turn_id
            data["nextChunk"] = self.chunk
            data["stage"] = self.stage
            data["canCancel"] = self.stage != "stopping"
            if self.provisional:
                data["provisional"] = self.provisional.decode()
        if self.review and not self.review.done.is_set():
            review = self.review.pages.review
            data["approval"] = dict(approvalId=review.approval_id,
                                    revision=self.review.pages.revision,
                                    category=review.preview.capability)
        if self.last:
            data["lastTurn"] = self.last
        if self.visible:
            data["visible"] = self.visible
        self.event("runtime.snapshot", data)

    def ready(self, controller):
        with self.changed:
            if self.closing or self.failed:
                return
            self.controller = controller
            self.phase = "idle"
            self.snapshot()

    def phase_event(self, phase, stage):
        self.phase, self.stage = phase, stage
        self.event(
            "phase.changed",
            dict(phase=phase, stage=stage, canCancel=stage != "stopping"),
            turn=True,
        )

    def generation(self):
        with self.changed:
            self.turn.check()
            self.phase_event("thinking", "generation")

    def publish(self, text):
        with self.changed:
            self.turn.check()
            data = text.encode()
            if b"\0" in data or len(self.provisional) + len(data) > ANSWER_BYTES:
                raise ModelError("The local answer exceeded the display limit. Try a shorter request.")
            self.provisional.extend(data)
            if monotonic() >= self.flush_at:
                self.flush_deltas()
            self.changed.notify_all()

    def flush_deltas(self):
        if self.sent_bytes == len(self.provisional):
            return
        while self.sent_bytes < len(self.provisional):
            end = min(self.sent_bytes + CHUNK_BYTES, len(self.provisional))
            while end < len(self.provisional) and self.provisional[end] & 0xc0 == 0x80:
                end -= 1
            text = self.provisional[self.sent_bytes:end].decode()
            self.event("reply.delta", dict(text=text), turn=True)
            self.sent_bytes = end
        self.flush_at = monotonic() + DELTA_INTERVAL

    def discard_provisional(self):
        self.provisional.clear()
        self.sent_bytes = 0
        self.flush_at = 0.0

    def page(self, index):
        wait = self.review
        review = wait.pages.review
        expires = utc(
            datetime.now(timezone.utc).timestamp() + review.expires_at - monotonic()
        )
        self.event(
            "approval.required",
            dict(
                approvalId=review.approval_id,
                revision=wait.pages.revision,
                category=review.preview.capability,
                preview=wait.page(index),
                page=index,
                pages=len(wait.pages.blocks),
                expires=expires,
                choices=["deny", "cancel"],
            ),
            turn=True,
        )

    def await_review(self, review):
        wait = ReviewWait(review)
        with self.changed:
            self.turn.check()
            self.review = wait
            self.phase_event("awaiting_confirmation", "review")
            self.page(0)
        decision = wait.wait()
        with self.changed:
            self.review = None
            if decision is Decision.CANCEL:
                self.stop_turn()
            self.turn.check()
            if decision is Decision.APPROVE:
                self.phase_event("executing", "execution")
        return decision

    def control(self, record):
        validate(record, self.session)
        if record["kind"] != "command":
            raise ValueError("Expected command")
        name, payload, tid = record["name"], record["payload"], record.get("turnId")

        def respond(code=None):
            self.enqueue(
                dict(
                    kind="response",
                    requestId=record["id"],
                    name="rejected" if code else "accepted",
                    payload=dict(
                        accepted=code is None,
                        code=code or "ok",
                        message="Request refused" if code else "Accepted",
                        retryable=code in ("busy", "not_ready"),
                    ),
                    **({"turnId": tid} if tid else {}),
                )
            )

        with self.changed:
            if self.failed or self.closing:
                raise BrokenPipeError
            if record["id"] in self.seen:
                return respond("duplicate")
            if name != "snapshot" or payload["refresh"]:
                self.seen.append(record["id"])
            if name == "shutdown":
                self.closing = True
                self.stop_turn()
                self.phase = "shutting_down"
                return respond()
            if name == "snapshot":
                if payload["refresh"] and self.review:
                    self.stop_turn()
                    self.phase_event("thinking", "stopping")
                respond()
                return self.snapshot()
            if name == "submit":
                if self.turn:
                    return respond("busy")
                if not self.controller:
                    return respond("not_ready")
                if tid in self.turn_ids:
                    return respond("stale")
                text = payload["text"].strip()
                if not text or text.casefold().split()[0] in {
                    "/confirm",
                    "/deny",
                    "/cancel",
                }:
                    return respond("invalid_origin")
                self.turn_ids.append(tid)
                self.turn_id, self.visible, self.chunk = tid, None, 0
                self.turn = Turn(on_generation=self.generation, on_text=self.publish)
                respond()
                self.phase_event("thinking", "routing")
                self.work = launch(
                    self.run_turn,
                    ("/chat " if payload["mode"] == "chat" else "") + text,
                )
                return
            if tid and tid != self.turn_id:
                return respond("stale")
            if name == "turn.cancel":
                if not self.turn or not self.turn.cancel():
                    return respond("stale")
                self.discard_provisional()
                if self.review:
                    self.review.done.set()
                    self.review = None
                respond()
                return self.phase_event("thinking", "stopping")
            if name.startswith("approval."):
                wait = self.review
                if (
                    not wait
                    or wait.done.is_set()
                    or (payload["approvalId"], payload["revision"])
                    != (wait.pages.review.approval_id, wait.pages.revision)
                ):
                    return respond("stale")
                if monotonic() >= wait.pages.review.expires_at:
                    return respond("expired")
                if name == "approval.page":
                    if (
                        payload["page"] >= len(wait.pages.blocks)
                        or payload["page"] > wait.next_page
                    ):
                        return respond("stale")
                    respond()
                    return self.page(payload["page"])
                choice = Decision(payload["decision"])
                if choice is Decision.APPROVE:
                    # No native confirmation surface in milestone 06.
                    return respond("unsupported")
                error = wait.resolve(choice)
                if not error and choice is Decision.CANCEL:
                    self.stop_turn()
                respond(error)
                if not error:
                    self.phase_event("thinking", "stopping" if choice is Decision.CANCEL else "routing")
                return
            respond("unsupported")

    def run_turn(self, text):
        result = None
        try:
            result = self.controller.respond(text, Origin.DESKTOP, turn=self.turn)
        except Interrupted:
            pass
        except Exception:
            # Never serialize exception messages, prompts or provider details.
            self.controller.runtime.cancel()
        try:
            with self.changed:
                self.finish(result)
        except Exception:
            self.fault()
        finally:
            if self.failed or self.closing:
                self.controller.runtime.close()

    def finish(self, result):
        turn = self.turn
        stopped = turn.stopped.is_set()
        if result is not None and not matches("answer", result.model_dump()):
            result = None
        uncertain = turn.effect in ("outcome unknown", "cancelled after dispatch") or (
            stopped and turn.disclosed
        )
        reason = {}
        if uncertain:
            outcome = "unknown"
            reason = {"reason": "dispatched"}
        elif turn.effect in ("executed", "partially completed"):
            outcome = "completed"
            reason = {
                "reason": "partial"
                if turn.effect == "partially completed"
                else "dispatched"
            }
        elif stopped:
            outcome = "cancelled"
        elif result is None or result.status == "error":
            outcome = "failed"
        else:
            outcome = "completed"
            if result.status == "partial":
                reason = {"reason": "partial"}
        if not stopped and result is not None:
            if result.status == "success":
                self.flush_deltas()
            self.visible = result.model_dump()
            self.event("reply.final", self.visible, turn=True)
        self.discard_provisional()
        self.event("turn.ended", dict(outcome=outcome, **reason), turn=True)
        self.last = dict(turnId=self.turn_id, outcome=outcome, **reason)
        self.turn_id = self.turn = self.review = None
        self.stage = None
        self.phase = "shutting_down" if self.closing else "error" if outcome == "failed" else "idle"
        self.changed.notify_all()

    def serve(self, reader, writer, initialize, health=None):
        def receive():
            try:
                while not self.closing:
                    self.control(read(reader))
            except Exception:
                self.fault()

        def warm():
            try:
                self.ready(initialize(self))
                if health is not None:
                    while True:
                        with self.changed:
                            if self.changed.wait_for(
                                lambda: self.closing or self.failed, timeout=2
                            ):
                                return
                        health()
            except Exception:
                with self.changed:
                    if not self.failed and not self.closing:
                        self.stop_turn()
                        self.closing = True
                        self.event(
                            "runtime.fault", dict(code="unavailable", recoverable=True)
                        )

        with self.changed:
            self.snapshot()
        launch(receive)
        launch(warm)
        try:
            while True:
                with self.changed:
                    while not (self.queue or self.failed or (self.closing and not self.turn)):
                        if self.sent_bytes < len(self.provisional):
                            delay = self.flush_at - monotonic()
                            if delay <= 0:
                                self.flush_deltas()
                                break
                            self.changed.wait(delay)
                        else:
                            self.changed.wait()
                    if self.failed:
                        raise ConnectionError
                    if not self.queue:
                        return
                    record = self.queue.popleft()
                write(writer, record)
        finally:
            self.fault()
            if self.controller and not self.turn:
                self.controller.runtime.close()
