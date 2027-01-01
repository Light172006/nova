"""One bootstrap read per launch. No application records until mutual proof."""

import hashlib
import hmac
import os
import re
import secrets
from contextlib import ExitStack
from threading import Timer

from desktop.protocol import UUID, exact, read, write


def proof(secret, role, session, host, worker):
    transcript = f"NOVA/1/{role}/{session}/{host}/{worker}".encode("ascii")
    return hmac.new(secret, transcript, hashlib.sha256).hexdigest()


def authenticate(secret, reader, writer):
    hello = read(reader)
    if (
        set(hello) != {"version", "sessionId", "host"}
        or type(hello["version"]) is not int
        or hello["version"] != 1
        or not re.fullmatch(UUID, hello["sessionId"])
        or not re.fullmatch("[0-9a-f]{64}", hello["host"])
    ):
        raise ValueError("Invalid handshake")
    session, host = hello["sessionId"], hello["host"]
    worker = secrets.token_hex(32)
    if host == worker:
        raise ValueError("Reflected challenge")
    write(
        writer,
        dict(
            **hello, worker=worker, mac=proof(secret, "worker", session, host, worker)
        ),
    )
    answer = read(reader)
    if (
        set(answer) != {"version", "sessionId", "mac"}
        or type(answer["version"]) is not int
        or answer["version"] != 1
        or answer["sessionId"] != session
        or not hmac.compare_digest(
            answer["mac"], proof(secret, "host", session, host, worker)
        )
    ):
        raise ValueError("Authentication failed")
    return session


def connect(stack: ExitStack, handles):
    import msvcrt

    def pipe(value, mode):
        handle = int(value)
        os.set_handle_inheritable(handle, False)
        flags = os.O_BINARY | (os.O_RDONLY if mode == "rb" else os.O_WRONLY)
        return stack.enter_context(
            os.fdopen(msvcrt.open_osfhandle(handle, flags), mode, buffering=0)
        )

    deadline = Timer(10, os._exit, args=(1,))
    deadline.daemon = True
    deadline.start()
    try:
        boot, r, w = handles
        reader, writer = pipe(r, "rb"), pipe(w, "wb")
        with pipe(boot, "rb") as bootstrap:
            secret = exact(bootstrap, 32)
        return authenticate(secret, reader, writer), reader, writer
    finally:
        deadline.cancel()
