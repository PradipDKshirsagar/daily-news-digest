from datetime import date

import pytest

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
            "• <b>AT&amp;T &lt;launch&gt;</b> — Big &amp; new. "
            '<a href="https://a.com/x?y=1&amp;z=2">R&amp;D Times</a> · <a href="https://b.com/2">Wire</a>'
        )
        assert second == '• <b>Second</b> — More. <a href="https://b.com/2">Wire</a>'

    def test_email_html_has_header_date_and_items(self, articles):
        page = delivery.email_html("Cricket", DIGEST, articles, today=date(2026, 12, 29))
        assert "Daily Digest: Cricket" in page and "Tuesday, 29 December 2026" in page
        assert page.count('<p style="margin:0 0 14px') == 2

    def test_subject(self):
        assert delivery.subject("Crypto", date(2026, 12, 29)) == "Daily Digest: Crypto · 29 Dec 2026"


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
        secrets.update(
            SMTP_USER="u",
            SMTP_PASSWORD="p",
            SMTP_HOST="smtp-relay.brevo.com",
            SMTP_PORT="587",
            EMAIL_FROM="Digest <digest@me.dev>",
        )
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
    targets, missing = delivery.resolve([Destination("email", "MAIL"), Destination("slack", "HOOK")])
    assert targets == [Target("email", "a@x.com", "email:MAIL")] and missing == ["HOOK"]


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
            if target.kind == "slack":
                raise RuntimeError("no_service")
            stubs.append(target.kind)

        monkeypatch.setattr(delivery, "send", send)
        topic = make_topic()
        path = config.HISTORY_DIR / "u" / "t.json"
        targets = [Target("email", "a@x.com", "email:A"), Target("slack", "https://hook", "slack:H")]
        with pytest.raises(RuntimeError, match="slack:H: RuntimeError: no_service"):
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
        targets = [Target("email", "a", "email:A"), Target("slack", "https://hook", "slack:H")]
        main.report_failure(make_topic(name="Cricket"), targets, RuntimeError("boom"))
        assert [k for k, _ in alerts] == ["email", "slack"]
        assert alerts[0][1] == "⚠️ Daily digest 'Cricket' failed: RuntimeError: boom"


def test_send_test_and_missing_secret_exit_code(monkeypatch, tmp_path, secrets, capsys):
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "asha.yaml").write_text(
        "deliver: [{email: ASHA_EMAIL}, {slack: ASHA_HOOK}]\ntopics: [{name: Cricket, queries: [IPL]}]\n"
    )
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "configs")
    monkeypatch.setattr(
        main.delivery, "resolve", lambda dests: ([Target("email", "a@x.com", "email:ASHA_EMAIL")], ["ASHA_HOOK"])
    )
    sent = []
    monkeypatch.setattr(main.delivery, "send_alert", lambda target, text: sent.append((target.label, text)))
    with pytest.raises(SystemExit) as e:
        main.main(["--send-test"])
    assert e.value.code == 1  # one destination's secret is missing
    assert sent == [("email:ASHA_EMAIL", "✅ Test message from Daily News Digest for 'Cricket'.")]
    assert "MISSING secret ASHA_HOOK" in capsys.readouterr().err


def test_slack_target_uses_existing_slack_format(monkeypatch, articles):
    posts = []
    monkeypatch.setattr(slack, "post", lambda url, text, **kw: posts.append((url, text)))
    delivery.send(Target("slack", "https://hook", "slack:H"), "AI", DIGEST, articles)
    [(url, text)] = posts
    assert url == "https://hook" and text.startswith("📰 *Daily Digest: AI*")
    assert "<https://b.com/2|Wire>" in text
