import json

import pytest

from news_digest import config, main, slack, sources, summarize


@pytest.fixture
def setup(monkeypatch, tmp_path, make_article):
    """Stubs fetching, Gemini and Slack; returns a dict recording what happened."""
    state = {"posts": [], "articles": [make_article(0, title="Agent launch"), make_article(1)]}
    monkeypatch.setattr(config, "HISTORY_FILE", tmp_path / "history.json")
    monkeypatch.setattr(sources, "collect_articles", lambda seen: state["articles"])
    monkeypatch.setattr(summarize, "generate", lambda prompt, client=None: "• *Agent launch* — big. [#0]")
    monkeypatch.setattr(slack, "post", lambda url, text, **kw: state["posts"].append(text))
    return state


def test_local_mode_prints_digest_and_does_not_save_history(setup, capsys):
    main.run(webhook_url=None)
    out = capsys.readouterr().out
    assert "Agent launch" in out and "Example: https://example.com/0" in out
    assert setup["posts"] == []
    assert not config.HISTORY_FILE.exists()


def test_slack_mode_posts_and_records_only_cited_articles(setup):
    main.run(webhook_url="https://hook")
    [text] = setup["posts"]
    assert text.startswith(f"*Daily Digest: {config.TOPIC}*")
    assert "<https://example.com/0|Example>" in text
    saved = json.loads(config.HISTORY_FILE.read_text())
    assert set(saved) == {"https://example.com/0", "agent launch"}


def test_no_articles_posts_notice_without_calling_model(setup, monkeypatch):
    setup["articles"] = []
    monkeypatch.setattr(summarize, "generate", lambda *a, **k: pytest.fail("model called"))
    main.run(webhook_url="https://hook")
    assert "No new relevant news" in setup["posts"][0]


def test_history_not_saved_when_slack_fails(setup, monkeypatch):
    def fail(*a, **k):
        raise RuntimeError("slack down")

    monkeypatch.setattr(slack, "post", fail)
    with pytest.raises(RuntimeError):
        main.run(webhook_url="https://hook")
    assert not config.HISTORY_FILE.exists()


def test_main_reports_failure_to_slack_and_exits_nonzero(setup, monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hook")
    monkeypatch.setattr(summarize, "generate", lambda *a, **k: "no bullets here")
    with pytest.raises(SystemExit) as e:
        main.main()
    assert e.value.code == 1
    assert setup["posts"][0].startswith(":warning: Daily digest failed: RuntimeError")
