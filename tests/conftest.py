import os
from pathlib import Path

import httpx
import pytest
from offline import sitecustomize

from nova import outbound
from nova.authorization import Authorization, Decision
from nova.settings import Settings

sitecustomize.install()
os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, (
    str(Path(__file__).with_name("offline")), os.environ.get("PYTHONPATH"),
)))
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["ANONYMIZED_TELEMETRY"] = "false"


@pytest.fixture
def reviewed_tools():
    """Independent synthetic session for tests that call a tool directly."""
    authorization = Authorization(lambda: ("permissions", "settings"))
    settings = Settings(allow_web=True, allow_cloud=True)
    flow = outbound.Outbound(
        authorization, authorization.begin_turn(), ("permissions", "settings"),
        lambda: settings, lambda _: Decision.APPROVE,
    )
    with flow.activate():
        yield
    authorization.close()


@pytest.fixture
def provider_wire(monkeypatch):
    attempts = []

    def install(handler):
        def record(request):
            attempts.append(request)
            return handler(request)
        monkeypatch.setattr(outbound, "_http_transport", lambda: httpx.MockTransport(record))
        return attempts

    return install


def approve(app):
    review = app.authorization.pending
    if review is None:
        return app.respond("/confirm")
    return app.decide_local(review, Decision.APPROVE)


@pytest.fixture
def mock_ollama_client(monkeypatch):
    """Reuse the HTTP stubs when the Windows worker uses a dedicated client."""
    class StubClient:
        def __init__(self, **options):
            self.options = options

        def post(self, url, **kwargs):
            return httpx.post(url, **{**self.options, **kwargs})

        def stream(self, method, url, **kwargs):
            return httpx.stream(method, url, **{**self.options, **kwargs})

        def close(self):
            pass

    monkeypatch.setattr(httpx, "Client", StubClient)
