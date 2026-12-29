import json
from datetime import date

import pytest
import requests

from news_digest import config, delivery, main, slack, sources, summarize
from news_digest.delivery import Target
from news_digest.models import Destination

DIGEST = "• *AT&T <launch>* — Big & new. [#0] [#1]\n\n• *Second* — More. [#1]"


@pytest.fixture
def articles(make_article):
    return [
        make_article(0, link="https://a.com/x?y=1&z=2", source="R&D Times"),
        make_article(1, link="https://b.com/2", source="Wire"),
    ]


@pytest.fixture
def secrets(monkeypatch):
    values = {}
    monkeypatch.setattr(delivery, "resolve_secret", lambda name: values.get(name))
    return values


class TestRendering:
    def test_parse_bullets(self):
        assert summarize.parse_bullets(DIGEST) == [
            ("AT&T <launch>", "Big & new.", [0, 1]),
            ("Second", "More.", [1]),
        ]
        assert summarize.parse_bullets("No new relevant news in the last 36 hours.") == [
            ("", "No new relevant news in the last 36 hours.", [])
        ]

    def test_html_items_escape_text_and_link_sources(self, articles):
        first, second = summarize.render_html_items(DIGEST, articles)
        assert first == (
            '• <b>AT&amp;T &lt;launch&gt;</b> — Big &amp; new. '
            '<a href="https://a.com/x?y=1&amp;z=2">R&amp;D Times</a> · <a href="https://b.com/2">Wire</a>'
        )
        assert second == '• <b>Second</b> — More. <a href="https://b.com/2">Wire</a>'

    def test_email_html_has_header_date_and_items(self, articles):
        page = delivery.email_html("Cricket", DIGEST, articles, today=date(2026, 12, 29))
        assert "Daily Digest: Cricket" in page and "Tuesday, 29 December 2026" in page
        assert page.count('<p style="margin:0 0 14px') == 2

    def test_subject(self):
        assert delivery.subject("Crypto", date(2026, 12, 29)) == "Daily Digest: Crypto · 29 Dec 2026"

    def test_telegram_chunks_split_at_story_boundaries(self, monkeypatch, articles):
        monkeypatch.setattr(delivery, "TELEGRAM_LIMIT", 200)
        digest = "\n\n".join(f"• *Story {i}* — {'x' * 60}. [#0]" for i in range(4))
        chunks = delivery.telegram_chunks("AI", digest, articles)
        assert len(chunks) > 1 and all(len(c) <= 200 for c in chunks)
        assert chunks[0].startswith("<b>📰 Daily Digest: AI</b>")
        assert sum(c.count("<b>Story") for c in chunks) == 4  # nothing lost or split mid-story


class TestTelegram:
    def test_sends_html_messages_to_chat(self, monkeypatch, secrets, fake_response):
        secrets["TELEGRAM_BOT_TOKEN"] = "tok"
        calls = []
        monkeypatch.setattr(requests, "post", lambda url, json, timeout: calls.append((url, json)) or fake_response(200, "{}"))
        delivery.send_telegram("42", ["one", "two"], sleep=lambda s: None)
        assert [c[1]["text"] for c in calls] == ["one", "two"]
        assert calls[0][0] == "https://api.telegram.org/bottok/sendMessage"
        assert calls[0][1]["chat_id"] == "42" and calls[0][1]["parse_mode"] == "HTML"

    def test_waits_retry_after_on_rate_limit(self, monkeypatch, secrets, fake_response):
        secrets["TELEGRAM_BOT_TOKEN"] = "tok"
        replies = [
            fake_response(429, json.dumps({"description": "Too Many Requests", "parameters": {"retry_after": 7}}),
                          headers={"content-type": "application/json"}),
            fake_response(200, "{}"),
        ]
        monkeypatch.setattr(requests, "post", lambda *a, **k: replies.pop(0))
        sleeps = []
        delivery.send_telegram("42", ["hi"], sleep=sleeps.append)
        assert sleeps == [7.0]

    def test_client_error_fails_fast_without_leaking_token(self, monkeypatch, secrets, fake_response):
        secrets["TELEGRAM_BOT_TOKEN"] = "secret-token"
        monkeypatch.setattr(
            requests, "post",
            lambda *a, **k: fake_response(400, json.dumps({"description": "Bad Request: chat not found"}),
                                          headers={"content-type": "application/json"}),
        )
        with pytest.raises(RuntimeError, match="chat not found") as e:
            delivery.send_telegram("42", ["hi"], sleep=lambda s: None)
        assert "secret-token" not in str(e.value)

    def test_network_errors_do_not_leak_token(self, monkeypatch, secrets):
        secrets["TELEGRAM_BOT_TOKEN"] = "secret-token"

        def boom(url, **kw):
            raise requests.ConnectionError(f"failed to reach {url}")

        monkeypatch.setattr(requests, "post", boom)
        with pytest.raises(RuntimeError) as e:
            delivery.send_telegram("42", ["hi"], attempts=2, sleep=lambda s: None)
        assert "secret-token" not in str(e.value) and "ConnectionError" in str(e.value)

    def test_requires_bot_token(self, secrets):
        with pytest.raises(RuntimeError, match="TELEGRAM_BOT_TOKEN is not set"):
            delivery.send_telegram("42", ["hi"])

    def test_chat_ids_from_updates(self, monkeypatch, secrets, fake_response):
        secrets["TELEGRAM_BOT_TOKEN"] = "tok"
        updates = {"result": [
            {"message": {"chat": {"id": 42, "first_name": "Asha", "last_name": "P"}}},
            {"message": {"chat": {"id": 42, "first_name": "Asha", "last_name": "P"}}},
            {"channel_post": {"chat": {"id": -100, "title": "MPSC alerts"}}},
        ]}
        monkeypatch.setattr(requests, "get", lambda *a, **k: fake_response(200, json.dumps(updates)))
        assert delivery.telegram_chat_ids() == [("42", "Asha P"), ("-100", "MPSC alerts")]


class FakeSMTP:
    instances = []

    def __init__(self, host, port, **kw):
        self.host, self.port, self.kw, self.log = host, port, kw, []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context):
        self.log.append("starttls")

    def login(self, user, password):
        self.log.append(("login", user, password))

    def send_message(self, msg):
        self.msg = msg


class TestEmail:
    @pytest.fixture(autouse=True)
    def smtp(self, monkeypatch):
        FakeSMTP.instances = []
        monkeypatch.setattr(delivery.smtplib, "SMTP_SSL", FakeSMTP)
        monkeypatch.setattr(delivery.smtplib, "SMTP", FakeSMTP)

    def test_gmail_ssl_default_with_bcc_recipients(self, secrets):
        secrets.update(SMTP_USER="bot@gmail.com", SMTP_PASSWORD="app-pass")
        delivery.send_email("a@x.com, b@y.com", "Subj", "plain", "<p>rich</p>")
        [s] = FakeSMTP.instances
        assert (s.host, s.port) == ("smtp.gmail.com", 465)
        assert s.log == [("login", "bot@gmail.com", "app-pass")]
        assert s.msg["Bcc"] == "a@x.com, b@y.com" and s.msg["To"] == "bot@gmail.com"
        assert s.msg["Subject"] == "Subj"
        parts = [p.get_content_type() for p in s.msg.iter_parts()]
        assert parts == ["text/plain", "text/html"]

    def test_starttls_on_other_ports_and_custom_from(self, secrets):
        secrets.update(SMTP_USER="u", SMTP_PASSWORD="p", SMTP_HOST="smtp-relay.brevo.com",
                       SMTP_PORT="587", EMAIL_FROM="Digest <digest@me.dev>")
        delivery.send_email("a@x.com", "S", "t", "<p>h</p>")
        [s] = FakeSMTP.instances
        assert (s.host, s.port) == ("smtp-relay.brevo.com", 587)
        assert s.log[0] == "starttls" and s.msg["From"] == "Digest <digest@me.dev>"

    def test_requires_credentials_and_recipients(self, secrets):
        with pytest.raises(RuntimeError, match="SMTP_USER and SMTP_PASSWORD"):
            delivery.send_email("a@x.com", "S", "t", "h")
        secrets.update(SMTP_USER="u", SMTP_PASSWORD="p")
        with pytest.raises(RuntimeError, match="no addresses"):
            delivery.send_email(" , ", "S", "t", "h")

    def test_send_dispatches_email_with_subject_and_html(self, secrets, articles):
        secrets.update(SMTP_USER="u", SMTP_PASSWORD="p")
        delivery.send(Target("email", "a@x.com", "email:A"), "Crypto", DIGEST, articles)
        msg = FakeSMTP.instances[0].msg
        assert msg["Subject"].startswith("Daily Digest: Crypto · ")
        html_part = msg.get_body(("html",)).get_content()
        assert '<a href="https://b.com/2">Wire</a>' in html_part
        assert "Wire: https://b.com/2" in msg.get_body(("plain",)).get_content()


def test_resolve_reports_missing_secrets(secrets):
    secrets["MAIL"] = "a@x.com"
    targets, missing = delivery.resolve([Destination("email", "MAIL"), Destination("telegram", "TG")])
    assert targets == [Target("email", "a@x.com", "email:MAIL")] and missing == ["TG"]


class TestRunDelivery:
    @pytest.fixture
    def stubs(self, monkeypatch, tmp_path, make_article):
        monkeypatch.setattr(config, "HISTORY_DIR", tmp_path / "history")
        monkeypatch.setattr(sources, "collect_articles", lambda topic, seen: [make_article(0, title="Launch")])
        monkeypatch.setattr(summarize, "generate", lambda prompt, client=None: "• *Launch* — big. [#0]")
        sent = []
        return sent

    def test_partial_failure_saves_history_and_raises(self, stubs, monkeypatch, make_topic):
        def send(target, name, digest, articles):
            if target.kind == "telegram":
                raise RuntimeError("chat not found")
            stubs.append(target.kind)

        monkeypatch.setattr(delivery, "send", send)
        topic = make_topic()
        path = config.HISTORY_DIR / "u" / "t.json"
        targets = [Target("email", "a@x.com", "email:A"), Target("telegram", "1", "telegram:T")]
        with pytest.raises(RuntimeError, match="telegram:T: RuntimeError: chat not found"):
            main.run(topic, mode="pipeline", history_file=path, targets=targets)
        assert stubs == ["email"] and path.exists()

    def test_all_failed_saves_no_history(self, stubs, monkeypatch, make_topic):
        monkeypatch.setattr(delivery, "send", lambda *a: (_ for _ in ()).throw(RuntimeError("down")))
        path = config.HISTORY_DIR / "t.json"
        with pytest.raises(RuntimeError):
            main.run(make_topic(), mode="pipeline", history_file=path, targets=[Target("email", "a", "email:A")])
        assert not path.exists()

    def test_failure_alert_goes_to_every_target(self, monkeypatch, make_topic):
        alerts = []
        monkeypatch.setattr(delivery, "send_alert", lambda target, text: alerts.append((target.kind, text)))
        targets = [Target("email", "a", "email:A"), Target("telegram", "1", "telegram:T")]
        main.report_failure(make_topic(name="Cricket"), targets, RuntimeError("boom"))
        assert [k for k, _ in alerts] == ["email", "telegram"]
        assert alerts[0][1] == "⚠️ Daily digest 'Cricket' failed: RuntimeError: boom"


def test_send_test_and_missing_secret_exit_code(monkeypatch, tmp_path, secrets, capsys):
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "asha.yaml").write_text(
        "deliver: [{email: ASHA_EMAIL}, {telegram: ASHA_TG}]\ntopics: [{name: Cricket, queries: [IPL]}]\n"
    )
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "configs")
    monkeypatch.setattr(main.delivery, "resolve", lambda dests: ([Target("email", "a@x.com", "email:ASHA_EMAIL")], ["ASHA_TG"]))
    sent = []
    monkeypatch.setattr(main.delivery, "send_alert", lambda target, text: sent.append((target.label, text)))
    with pytest.raises(SystemExit) as e:
        main.main(["--send-test"])
    assert e.value.code == 1  # one destination's secret is missing
    assert sent == [("email:ASHA_EMAIL", "✅ Test message from Daily News Digest for 'Cricket'.")]
    assert "MISSING secret ASHA_TG" in capsys.readouterr().err


def test_slack_target_uses_existing_slack_format(monkeypatch, articles):
    posts = []
    monkeypatch.setattr(slack, "post", lambda url, text, **kw: posts.append((url, text)))
    delivery.send(Target("slack", "https://hook", "slack:H"), "AI", DIGEST, articles)
    [(url, text)] = posts
    assert url == "https://hook" and text.startswith("*Daily Digest: AI*")
    assert "<https://b.com/2|Wire>" in text
