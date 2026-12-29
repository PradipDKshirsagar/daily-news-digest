import pytest
import requests

from news_digest import slack


def scripted_post(monkeypatch, outcomes):
    calls = []

    def post(url, json, timeout):
        calls.append(json)
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(requests, "post", post)
    return calls


def test_success_posts_text_once(monkeypatch, fake_response):
    calls = scripted_post(monkeypatch, [fake_response(200, "ok")])
    slack.post("https://hook", "hello", sleep=lambda s: None)
    assert calls == [{"text": "hello", "unfurl_links": False, "unfurl_media": False}]


def test_retries_server_errors_rate_limits_and_network_errors(monkeypatch, fake_response):
    sleeps = []
    calls = scripted_post(
        monkeypatch, [fake_response(500, "oops"), requests.ConnectionError("x"), fake_response(200, "ok")]
    )
    slack.post("https://hook", "hi", attempts=3, sleep=sleeps.append)
    assert len(calls) == 3 and sleeps == [2, 4]

    scripted_post(monkeypatch, [fake_response(429, "slow down"), fake_response(200, "ok")])
    slack.post("https://hook", "hi", sleep=lambda s: None)


def test_client_errors_fail_immediately_with_slack_message(monkeypatch, fake_response):
    calls = scripted_post(monkeypatch, [fake_response(400, "messages_tab_disabled")])
    with pytest.raises(RuntimeError, match="messages_tab_disabled"):
        slack.post("https://hook", "hi", sleep=lambda s: None)
    assert len(calls) == 1


def test_gives_up_after_all_attempts(monkeypatch, fake_response):
    scripted_post(monkeypatch, [fake_response(503, "down")] * 3)
    with pytest.raises(RuntimeError, match="after 3 attempts: HTTP 503"):
        slack.post("https://hook", "hi", sleep=lambda s: None)
