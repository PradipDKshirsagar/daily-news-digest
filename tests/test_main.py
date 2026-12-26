import json

import pytest

from news_digest import config, main, slack, sources, summarize


@pytest.fixture
def setup(monkeypatch, tmp_path, make_article, make_topic):
    """Stubs fetching, Gemini and Slack; returns a dict recording what happened."""
    for var in ("SLACK_WEBHOOK_URL", "SLACK_WEBHOOK_URL_TEST", "SLACK_WEBHOOK_URL_OTHER"):
        monkeypatch.delenv(var, raising=False)
    state = {
        "posts": [],
        "articles": [make_article(0, title="Agent launch"), make_article(1)],
        "topic": make_topic(),
    }
    monkeypatch.setattr(config, "HISTORY_DIR", tmp_path / "history")
    monkeypatch.setattr(sources, "collect_articles", lambda topic, seen: state["articles"])
    monkeypatch.setattr(summarize, "generate", lambda prompt, client=None: "• *Agent launch* — big. [#0]")
    monkeypatch.setattr(slack, "post", lambda url, text, **kw: state["posts"].append((url, text)))
    return state


def history_file(topic):
    return config.HISTORY_DIR / f"{topic.slug}.json"


def test_local_mode_prints_digest_and_does_not_save_history(setup, capsys):
    main.run(setup["topic"], webhook_url=None)
    out = capsys.readouterr().out
    assert "Daily Digest: Test topic" in out
    assert "Agent launch" in out and "Example: https://example.com/0" in out
    assert setup["posts"] == []
    assert not history_file(setup["topic"]).exists()


def test_slack_mode_posts_and_records_only_cited_articles(setup):
    main.run(setup["topic"], webhook_url="https://hook")
    [(url, text)] = setup["posts"]
    assert url == "https://hook"
    assert text.startswith("*Daily Digest: Test topic*")
    assert "<https://example.com/0|Example>" in text
    saved = json.loads(history_file(setup["topic"]).read_text())
    assert set(saved) == {"https://example.com/0", "agent launch"}


def test_no_articles_posts_notice_without_calling_model(setup, monkeypatch):
    setup["articles"] = []
    monkeypatch.setattr(summarize, "generate", lambda *a, **k: pytest.fail("model called"))
    main.run(setup["topic"], webhook_url="https://hook")
    assert "No new relevant news" in setup["posts"][0][1]


def test_history_not_saved_when_slack_fails(setup, monkeypatch):
    def fail(*a, **k):
        raise RuntimeError("slack down")

    monkeypatch.setattr(slack, "post", fail)
    with pytest.raises(RuntimeError):
        main.run(setup["topic"], webhook_url="https://hook")
    assert not history_file(setup["topic"]).exists()


def test_webhook_prefers_topic_specific_env_var(setup, monkeypatch):
    topic = setup["topic"]
    assert main.webhook_for(topic) is None
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://default")
    assert main.webhook_for(topic) == "https://default"
    monkeypatch.setenv("SLACK_WEBHOOK_URL_TEST", "https://topic")
    assert main.webhook_for(topic) == "https://topic"
    monkeypatch.setenv("SLACK_WEBHOOK_URL_TEST", "")  # unset GitHub secret -> empty string
    assert main.webhook_for(topic) == "https://default"


def test_main_runs_all_topics_and_continues_after_a_failure(setup, monkeypatch, make_topic):
    good, bad = make_topic(slug="test"), make_topic(slug="other", name="Other")
    monkeypatch.setattr(config, "TOPICS", [bad, good])
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hook")

    def collect(topic, seen):
        if topic.slug == "other":
            raise RuntimeError("feeds down")
        return setup["articles"]

    monkeypatch.setattr(sources, "collect_articles", collect)
    with pytest.raises(SystemExit) as e:
        main.main([])
    assert e.value.code == 1
    texts = [t for _, t in setup["posts"]]
    assert texts[0].startswith(":warning: Daily digest *Other* failed: RuntimeError: feeds down")
    assert texts[1].startswith("*Daily Digest: Test topic*")
    assert history_file(good).exists() and not history_file(bad).exists()


def test_main_runs_only_requested_topics(setup, monkeypatch, make_topic):
    monkeypatch.setattr(config, "TOPICS", [make_topic(slug="test"), make_topic(slug="other")])
    ran = []
    monkeypatch.setattr(main, "run", lambda topic, url: ran.append(topic.slug))
    main.main(["other"])
    assert ran == ["other"]


def test_main_rejects_unknown_topic(setup):
    with pytest.raises(SystemExit, match="Unknown topic"):
        main.main(["nope"])


def test_configured_topics_are_valid():
    slugs = [t.slug for t in config.TOPICS]
    assert len(slugs) == len(set(slugs))
    for t in config.TOPICS:
        assert t.region in config.REGIONS
        assert t.queries or t.outlet_feeds
        assert t.slug.isidentifier() and t.slug == t.slug.lower()
