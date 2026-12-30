import json

import pytest

from news_digest import config, main, slack, sources, summarize


def title(text):
    """'📰 *Daily Digest: X* · Tue 29 Dec 2026\n...' -> '*Daily Digest: X*'"""
    return text.split("\n")[0].removeprefix("📰 ").split(" · ")[0]


@pytest.fixture
def setup(monkeypatch, tmp_path, make_article, make_topic):
    """Stubs fetching, Gemini and Slack; returns a dict recording what happened."""
    for var in (
        "SLACK_WEBHOOK_URL",
        "SLACK_WEBHOOK_URL_TEST",
        "SLACK_WEBHOOK_URL_OTHER",
        "DIGEST_SECRETS",
        "ASHA_HOOK",
    ):
        monkeypatch.delenv(var, raising=False)
    state = {
        "posts": [],
        "articles": [make_article(0, title="Agent launch"), make_article(1)],
        "topic": make_topic(),
    }
    monkeypatch.setattr(config, "HISTORY_DIR", tmp_path / "history")
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "configs")  # empty: built-in topics
    monkeypatch.setattr(config, "MODE", "pipeline")
    monkeypatch.setattr(main.agent, "run_agent", lambda *a, **k: pytest.fail("agent called"))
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
    assert text.startswith("📰 *Daily Digest: Test topic*")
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
    assert texts[0].startswith("⚠️ Daily digest 'Other' failed: RuntimeError: feeds down")
    assert texts[1].startswith("📰 *Daily Digest: Test topic*")
    assert history_file(good).exists() and not history_file(bad).exists()


def test_main_runs_only_requested_topics(setup, monkeypatch, make_topic):
    monkeypatch.setattr(config, "TOPICS", [make_topic(slug="test"), make_topic(slug="other")])
    monkeypatch.setattr(config, "MODE", "agent")
    ran = []
    monkeypatch.setattr(main, "run", lambda topic, mode, history_file, targets, **kw: ran.append((topic.slug, mode)))
    main.main(["other"])
    main.main(["--pipeline", "other"])
    assert ran == [("other", "agent"), ("other", "pipeline")]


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


def test_agent_mode_uses_agent_result_including_searched_articles(setup, monkeypatch, make_article):
    from types import SimpleNamespace

    found = make_article(9, title="Found by search", link="https://found", source="Reuters")
    pool = setup["articles"] + [found]
    monkeypatch.setattr(
        main.agent,
        "run_agent",
        lambda topic, articles, seen, client=None: SimpleNamespace(
            digest="• *Found* — x. [#2]", cited=[found], articles=pool
        ),
    )
    main.run(setup["topic"], webhook_url="https://hook", mode="agent")
    assert "<https://found|Reuters>" in setup["posts"][0][1]
    assert "https://found" in json.loads(history_file(setup["topic"]).read_text())


def test_agent_failure_falls_back_to_pipeline(setup, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("agent broke")

    monkeypatch.setattr(main.agent, "run_agent", boom)
    main.run(setup["topic"], webhook_url="https://hook", mode="agent")
    assert "Agent launch" in setup["posts"][0][1]


# --- user configs ---


def write_config(directory, name, text):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return path


def test_runs_every_config_file_with_its_own_webhook_and_history(setup, monkeypatch, tmp_path):
    write_config(config.CONFIG_DIR, "default.yaml", "topics: [{name: Owner news, queries: [x]}]\n")
    write_config(
        config.CONFIG_DIR, "asha.yaml", "slack_webhook: ASHA_HOOK\ntopics: [{name: Cricket, queries: [IPL]}]\n"
    )
    write_config(config.CONFIG_DIR / "examples", "ignored.yaml", "topics: [{name: Nope, queries: [x]}]\n")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://owner")
    monkeypatch.setenv("DIGEST_SECRETS", json.dumps({"ASHA_HOOK": "https://asha"}))

    main.main([])

    assert [(url, title(text)) for url, text in setup["posts"]] == [
        ("https://asha", "*Daily Digest: Cricket*"),
        ("https://owner", "*Daily Digest: Owner news*"),
    ]
    assert (config.HISTORY_DIR / "asha" / "cricket.json").exists()
    assert (config.HISTORY_DIR / "owner-news.json").exists()  # default profile: original layout


def test_config_from_secret_runs_like_a_file(setup, monkeypatch):
    write_config(config.CONFIG_DIR, "default.yaml", "topics: [{name: Owner news, queries: [x]}]\n")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://owner")
    monkeypatch.setenv(
        "DIGEST_SECRETS",
        json.dumps(
            {
                "DIGEST_CONFIG_PRADIP": "topics: [{name: Cricket, queries: [IPL]}]\n",
                "DIGEST_CONFIG_EMPTY": "",
            }
        ),
    )

    main.main([])

    assert sorted(title(text) for _, text in setup["posts"]) == [
        "*Daily Digest: Cricket*",
        "*Daily Digest: Owner news*",
    ]
    assert (config.HISTORY_DIR / "pradip" / "cricket.json").exists()  # same key as pradip.yaml


def test_local_file_wins_over_secret_with_same_name(setup, monkeypatch):
    write_config(config.CONFIG_DIR, "pradip.yaml", "topics: [{name: From file, queries: [x]}]\n")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://owner")
    monkeypatch.setenv("DIGEST_CONFIG_PRADIP", "topics: [{name: From secret, queries: [x]}]\n")

    main.main([])

    assert [title(text) for _, text in setup["posts"]] == ["*Daily Digest: From file*"]


def test_broken_secret_config_names_the_secret(setup, monkeypatch, capsys):
    write_config(config.CONFIG_DIR, "good.yaml", "topics: [{name: Good, queries: [x]}]\n")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://owner")
    monkeypatch.setenv("DIGEST_CONFIG_PRADIP", "topics: [{name: Typo, querys: [x]}]\n")
    with pytest.raises(SystemExit):
        main.main([])
    assert "secret DIGEST_CONFIG_PRADIP: topic 1 (Typo): unknown key 'querys'" in capsys.readouterr().err
    assert [title(text) for _, text in setup["posts"]] == ["*Daily Digest: Good*"]


def test_explicit_config_ignores_secret_configs(setup, monkeypatch, tmp_path):
    path = write_config(tmp_path, "mine.yaml", "topics: [{name: Mine, queries: [x]}]\n")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://owner")
    monkeypatch.setenv("DIGEST_CONFIG_PRADIP", "topics: [{name: Secret, queries: [x]}]\n")

    main.main(["-c", str(path)])

    assert [title(text) for _, text in setup["posts"]] == ["*Daily Digest: Mine*"]


def test_bad_config_is_reported_but_others_still_run(setup, monkeypatch, capsys):
    write_config(config.CONFIG_DIR, "bad.yaml", "topics: [{name: Typo, querys: [x]}]\n")
    write_config(config.CONFIG_DIR, "good.yaml", "topics: [{name: Good, queries: [x]}]\n")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://owner")
    with pytest.raises(SystemExit) as e:
        main.main([])
    assert e.value.code == 1
    err = capsys.readouterr().err
    assert "unknown key 'querys'. Did you mean 'queries'?" in err
    assert [title(text) for _, text in setup["posts"]] == ["*Daily Digest: Good*"]


def test_missing_named_secret_warns_and_prints_instead_of_posting(setup, capsys):
    write_config(config.CONFIG_DIR, "asha.yaml", "slack_webhook: ASHA_HOOK\ntopics: [{name: C, queries: [x]}]\n")
    main.main([])
    out = capsys.readouterr()
    assert "secret ASHA_HOOK" in out.err and "not set" in out.err
    assert setup["posts"] == []
    assert "Daily Digest: C" in out.out


def test_config_flag_uses_only_that_file(setup, monkeypatch, tmp_path):
    write_config(config.CONFIG_DIR, "default.yaml", "topics: [{name: Skipped, queries: [x]}]\n")
    other = write_config(tmp_path, "mine.yaml", "topics: [{name: Mine, queries: [x]}]\n")
    ran = []
    monkeypatch.setattr(main, "run", lambda topic, mode, history_file, targets, **kw: ran.append(topic.slug))
    main.main(["--config", str(other)])
    assert ran == ["mine"]


def test_check_validates_without_running(setup, monkeypatch, capsys):
    write_config(config.CONFIG_DIR, "asha.yaml", "topics: [preset_typo]\n")
    monkeypatch.setattr(main, "run", lambda *a, **k: pytest.fail("ran"))
    with pytest.raises(SystemExit):
        main.main(["--check"])
    assert "unknown preset 'preset_typo'" in capsys.readouterr().err

    write_config(config.CONFIG_DIR, "asha.yaml", "topics: [crypto, {name: Cricket, queries: [IPL]}]\n")
    main.main(["--check"])
    out = capsys.readouterr().out
    assert "crypto: Crypto" in out and "cricket: Cricket" in out and "All configs are valid." in out


def test_dry_run_lists_articles_without_gemini_or_slack(setup, monkeypatch, capsys):
    monkeypatch.setattr(summarize, "generate", lambda *a, **k: pytest.fail("model called"))
    write_config(config.CONFIG_DIR, "a.yaml", "topics: [{name: Cricket, queries: [IPL]}]\n")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://owner")
    with pytest.raises(SystemExit) as e:
        main.main(["--dry-run"])
    assert e.value.code == 0
    assert "Cricket [cricket]: 2 articles" in capsys.readouterr().out
    assert setup["posts"] == []


def test_shipped_configs_are_valid():
    from news_digest import user_config

    files = user_config.config_files(config.CONFIG_DIR) + user_config.config_files(config.CONFIG_DIR / "examples")
    assert files, "expected configs/default.yaml and an example"
    for f in files:
        assert user_config.load_file(f).topics


def test_public_config_is_archived_and_private_one_is_not(setup, monkeypatch, tmp_path):
    site_dir, summary = tmp_path / "site", tmp_path / "summary.md"
    write_config(
        config.CONFIG_DIR,
        "default.yaml",
        "public: true\ntopics: [{name: India news, slug: india-news, queries: [x]}]\n",
    )
    monkeypatch.setenv("DIGEST_CONFIG_PRADIP", "topics: [{name: Secret hobby, slug: hobby, queries: [x]}]\n")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://owner")
    monkeypatch.setenv("DIGEST_SITE_DIR", str(site_dir))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    main.main([])

    [day_dir] = [p for p in (site_dir / "data").iterdir() if p.name != "runs"]
    assert [p.name for p in day_dir.iterdir()] == ["india-news.json"]
    record = json.loads((day_dir / "india-news.json").read_text())
    assert record["stories"] == [
        {
            "headline": "Agent launch",
            "summary": "big.",
            "sources": [{"name": "Example", "url": "https://example.com/0"}],
        }
    ]
    [run_file] = (site_dir / "data" / "runs").iterdir()
    run = json.loads(run_file.read_text())
    assert [t["slug"] for t in run["topics"]] == ["india-news"]  # private topic never published
    assert run["totals"]["stories"] == 1
    index = (site_dir / "index.html").read_text()
    assert "Agent launch" in index and "Secret hobby" not in index
    job = summary.read_text()
    assert "`india-news`" in job and "private config (1 topic)" in job
    assert "hobby" not in job.lower()


def test_no_site_dir_writes_no_archive(setup, monkeypatch, tmp_path):
    write_config(config.CONFIG_DIR, "default.yaml", "public: true\ntopics: [{name: News, queries: [x]}]\n")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://owner")
    monkeypatch.delenv("DIGEST_SITE_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    main.main([])
    assert not any(tmp_path.glob("**/index.html"))
