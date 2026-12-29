import json

import pytest
import yaml

from news_digest import config, user_config
from news_digest.models import Destination
from news_digest.user_config import ConfigError, parse_profile


def profile(text: str, key: str = "asha"):
    return parse_profile(yaml.safe_load(text), key)


class TestCustomTopics:
    def test_minimal_topic_gets_defaults(self):
        p = profile("topics:\n  - name: Pune city news\n    queries: [Pune news, PMC]\n")
        [t] = p.topics
        assert (t.slug, t.name, t.queries, t.region) == ("pune-city-news", "Pune city news", ["Pune news", "PMC"], "US")
        assert t.outlet_feeds == {} and t.hn_keywords == []
        assert "Pune city news" in t.focus
        assert t.preferred_sources == config.DEFAULT_PREFERRED_SOURCES

    def test_all_fields(self):
        p = profile(
            """
topics:
  - name: Cricket
    slug: cric
    queries: IPL
    region: IN
    focus: "Match results.\n  Skip betting."
    preferred_sources: [ESPNcricinfo]
    outlet_feeds: {ESPNcricinfo: "https://espn/feed"}
    hn_keywords: [cricket]
    language: Hindi
"""
        )
        [t] = p.topics
        assert t.slug == "cric" and t.queries == ["IPL"] and t.region == "IN"
        assert t.focus == "Match results. Skip betting. Write the digest in Hindi."
        assert t.preferred_sources == ["ESPNcricinfo"] and t.outlet_feeds == {"ESPNcricinfo": "https://espn/feed"}
        assert t.hn_keywords == ["cricket"]

    def test_non_latin_name_needs_slug(self):
        with pytest.raises(ConfigError, match="Add 'slug: something'"):
            profile("topics: [{name: एमपीएससी, queries: [x]}]")
        [t] = profile("topics: [{name: एमपीएससी, slug: mpsc-mr, queries: [x]}]").topics
        assert t.slug == "mpsc-mr" and t.name == "एमपीएससी"


class TestPresets:
    def test_preset_by_name_or_shorthand(self):
        p = profile("topics:\n  - preset: crypto\n  - india\n")
        assert [t.slug for t in p.topics] == ["crypto", "india"]
        assert p.topics[0] == next(t for t in config.TOPICS if t.slug == "crypto")

    def test_preset_overrides_keep_the_rest(self):
        [t] = profile("topics: [{preset: india, name: Markets (short), region: IN-MR, language: Marathi}]").topics
        base = next(t for t in config.TOPICS if t.slug == "india")
        assert t.slug == "markets-short" and t.region == "IN-MR"
        assert t.outlet_feeds == base.outlet_feeds and t.queries == base.queries
        assert t.focus == base.focus + " Write the digest in Marathi."

    def test_unknown_preset(self):
        with pytest.raises(ConfigError, match="unknown preset 'cryto'. Available: ai, crypto"):
            profile("topics: [cryto]")


class TestErrors:
    @pytest.mark.parametrize(
        "text, message",
        [
            ("topics: [{name: X, querys: [a]}]", "unknown key 'querys'. Did you mean 'queries'?"),
            ("topic: []", "unknown key 'topic'. Did you mean 'topics'?"),
            ("topics: []", "'topics' must be a non-empty list"),
            ("[1, 2]", "must contain 'topics:'"),
            ("topics: [{queries: [a]}]", "a custom topic needs a 'name'"),
            ("topics: [{name: X}]", "add 'queries'"),
            ("topics: [{name: X, queries: [a], region: FR}]", "unknown region 'FR'. Available: US, IN"),
            ("topics: [{name: X, queries: [1, '']}]", "'queries' must be a list of non-empty text"),
            ("topics: [{name: X, outlet_feeds: {A: not-a-url}}]", "'outlet_feeds' must map outlet names to feed URLs"),
            ("topics: [{name: X, queries: [a]}, {name: x, queries: [b]}]", "two topics share the id 'x'"),
            ("topics: [42]", "each topic must be a mapping"),
        ],
    )
    def test_messages_point_at_the_problem(self, text, message):
        with pytest.raises(ConfigError, match=message.replace("(", r"\(").replace(")", r"\)")):
            profile(text)

    def test_error_names_file_and_topic(self):
        with pytest.raises(ConfigError, match=r"^asha: topic 2 \(Cricket\): unknown key"):
            profile("topics: [{name: A, queries: [x]}, {name: Cricket, querys: [x]}]")


class TestDelivery:
    def test_profile_and_topic_destinations(self):
        p = profile(
            """
deliver:
  - email: ASHA_EMAIL
  - telegram: ASHA_TG
topics:
  - {name: A, queries: [x]}
  - {name: B, queries: [x], deliver: [{slack: HOOK_B}]}
"""
        )
        a, b = p.topics
        assert p.destinations_for(a) == [Destination("email", "ASHA_EMAIL"), Destination("telegram", "ASHA_TG")]
        assert p.destinations_for(b) == [Destination("slack", "HOOK_B")]  # replaces the profile's

    def test_slack_webhook_shorthand_combines_with_deliver(self):
        p = profile("slack_webhook: HOOK\ndeliver: {email: MAIL}\ntopics: [{name: A, queries: [x]}]")
        assert p.destinations == [Destination("slack", "HOOK"), Destination("email", "MAIL")]

    def test_no_destinations_means_default_chain(self):
        p = profile("topics: [{name: A, queries: [x]}]")
        assert p.destinations_for(p.topics[0]) == []

    @pytest.mark.parametrize(
        "deliver, message",
        [
            ("- email: asha@example.com", "looks like an email address"),
            ("- telegram: '123456789'", "looks like a chat id"),
            ("- telegram: -100123", "looks like a chat id"),
            ("- slack: https://hooks.slack.com/services/T/B/x", "looks like a URL"),
            ("- whatsapp: X", "unknown key 'whatsapp'"),
            ("- emial: X", "Did you mean 'email'"),
            ("- {email: A, slack: B}", "each 'deliver' entry must be one of"),
            ("[]", "'deliver' must be a list"),
            ("- email: my mail", "not a valid secret name"),
        ],
    )
    def test_rejects_raw_addresses_and_bad_entries(self, deliver, message):
        text = f"deliver:\n  {deliver}\ntopics: [{{name: A, queries: [x]}}]" if deliver.startswith("-") \
            else f"deliver: {deliver}\ntopics: [{{name: A, queries: [x]}}]"
        with pytest.raises(ConfigError, match=message):
            profile(text)

    def test_rejects_pasted_slack_url_in_shorthand(self):
        with pytest.raises(ConfigError, match="looks like a URL"):
            profile("slack_webhook: https://hooks.slack.com/services/T/B/x\ntopics: [{name: A, queries: [x]}]")

    def test_resolve_secret_from_env_then_digest_secrets(self, monkeypatch):
        monkeypatch.delenv("HOOK_X", raising=False)
        monkeypatch.setenv("DIGEST_SECRETS", json.dumps({"HOOK_X": "https://json", "EMPTY": ""}))
        assert user_config.resolve_secret("HOOK_X") == "https://json"
        assert user_config.resolve_secret("EMPTY") is None
        assert user_config.resolve_secret("MISSING") is None
        monkeypatch.setenv("HOOK_X", "https://env")
        assert user_config.resolve_secret("HOOK_X") == "https://env"
        monkeypatch.setenv("DIGEST_SECRETS", "not json")
        monkeypatch.delenv("HOOK_X")
        assert user_config.resolve_secret("HOOK_X") is None


class TestFiles:
    def test_load_file_uses_file_stem_as_key(self, tmp_path):
        f = tmp_path / "Asha Patil.yaml"
        f.write_text("name: Asha\ntopics: [crypto]\n", encoding="utf-8")
        p = user_config.load_file(f)
        assert (p.key, p.name, [t.slug for t in p.topics]) == ("asha-patil", "Asha", ["crypto"])

    def test_invalid_yaml_reports_line(self, tmp_path):
        f = tmp_path / "bad.yaml"
        f.write_text("topics:\n  - name: [unclosed\n", encoding="utf-8")
        with pytest.raises(ConfigError, match=r"bad.yaml: not valid YAML \(line \d+\)"):
            user_config.load_file(f)

    def test_config_files_are_top_level_yaml_only(self, tmp_path):
        for name in ["b.yaml", "a.yml", "notes.txt"]:
            (tmp_path / name).write_text("x")
        (tmp_path / "examples").mkdir()
        (tmp_path / "examples" / "c.yaml").write_text("x")
        assert [p.name for p in user_config.config_files(tmp_path)] == ["a.yml", "b.yaml"]
        assert user_config.config_files(tmp_path / "missing") == []
