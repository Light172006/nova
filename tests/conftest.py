import httpx
import pytest

from nova.authorization import Decision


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
