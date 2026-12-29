import json
import os
import time

import pytest
import requests

from news_digest.config import Topic
from news_digest.models import Article


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None, encoding="utf-8"):
        self.status_code = status
        self.content = body if isinstance(body, bytes) else body.encode()
        self.text = self.content.decode()
        self.headers = headers or {}
        self.encoding = encoding

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if not self.ok:
            raise requests.HTTPError(f"{self.status_code} error")

    def iter_content(self, chunk_size):
        yield self.content[:chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def fake_response():
    return FakeResponse


@pytest.fixture
def make_article():
    def make(i=0, **kw):
        defaults = dict(
            title=f"Story {i}",
            link=f"https://example.com/{i}",
            source="Example",
            published=time.time() - i * 60,
        )
        return Article(**{**defaults, **kw})

    return make


@pytest.fixture
def make_topic():
    def make(**kw):
        defaults = dict(
            slug="test",
            name="Test topic",
            focus="Things that matter.",
            queries=[],
            outlet_feeds={},
            preferred_sources=["Reuters", "The Verge"],
        )
        return Topic(**{**defaults, **kw})

    return make


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail loudly if a test makes a real HTTP request."""

    def blocked(*args, **kwargs):
        raise AssertionError(f"Unexpected network call: {args[:1]}")

    monkeypatch.setattr(requests, "get", blocked)
    monkeypatch.setattr(requests, "post", blocked)
    for var in list(os.environ):
        if var.startswith("DIGEST_CONFIG_"):
            monkeypatch.delenv(var)
