import time
from datetime import date
from email.utils import formatdate
from types import SimpleNamespace

import pytest
import requests
from google.genai import errors, types

from news_digest import agent, config

NOW = time.time()


def call(name, **args):
    return types.FunctionCall(name=name, args=args)


def publish(*bullets):
    return call(
        "publish_digest",
        bullets=[{"headline": h, "summary": s, "article_ids": ids} for h, s, ids in bullets],
    )


class ScriptedClient:
    """Fake Gemini client: each generate_content call returns the next scripted turn.

    A turn is a list of FunctionCalls, a string (plain text reply), or an exception.
    """

    def __init__(self, turns):
        self.turns = list(turns)
        self.requests = []
        self.models = self

    def generate_content(self, model, contents, config):
        self.requests.append(SimpleNamespace(model=model, contents=list(contents), config=config))
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        if isinstance(turn, str):
            content = types.Content(role="model", parts=[types.Part(text=turn)])
            return SimpleNamespace(candidates=[SimpleNamespace(content=content)], function_calls=None)
        content = types.Content(role="model", parts=[types.Part(function_call=c) for c in turn])
        return SimpleNamespace(candidates=[SimpleNamespace(content=content)], function_calls=turn)


@pytest.fixture
def articles(make_article):
    return [
        make_article(0, title="Model launch", link="https://news.google.com/rss/articles/abc", source="Blog"),
        make_article(1, title="Agent framework", link="https://site.com/agent", source="Reuters", preferred=True),
    ]


def run(topic, articles, turns, seen=None):
    client = ScriptedClient(turns)
    result = agent.run_agent(topic, articles, seen or {}, client=client, today=date(2026, 12, 26), now=NOW)
    return result, client


def test_publishes_directly(make_topic, articles):
    result, client = run(make_topic(), articles, [[publish(("Launch", "Big.", [0]))]])
    assert result.digest == "• *Launch* — Big. [#0]"
    assert result.cited == [articles[0]]
    assert len(client.requests) == 1
    req = client.requests[0]
    assert "[#1] ★ Agent framework (Reuters)" in req.contents[0].parts[0].text
    assert "Test topic" in req.config.system_instruction
    assert req.config.automatic_function_calling.disable is True


def test_read_then_publish_sends_article_text_back(make_topic, articles, monkeypatch, fake_response):
    page = (
        "<html><nav><p>Menu menu menu menu menu menu menu menu menu menu</p></nav>"
        "<p>The framework lets agents call tools across apps, released today under MIT.</p></html>"
    )
    monkeypatch.setattr(
        requests, "get", lambda url, **kw: fake_response(body=page, headers={"content-type": "text/html"})
    )
    result, client = run(
        make_topic(), articles, [[call("read_article", id=1)], [publish(("Framework", "Tools.", [1]))]]
    )
    assert result.reads == 1 and result.digest.startswith("• *Framework*")
    tool_reply = client.requests[1].contents[-1].parts[0].function_response
    assert tool_reply.name == "read_article"
    assert tool_reply.response["text"] == "The framework lets agents call tools across apps, released today under MIT."


def test_read_refuses_google_news_and_bad_ids_without_spending_budget(make_topic, articles):
    r = agent.AgentRun(make_topic(), articles, {}, cutoff=0)
    assert "cannot be read" in r.read_article(0)["error"]
    assert "No article" in r.read_article(99)["error"]
    assert r.reads == 0


def test_read_budget_is_enforced(make_topic, articles, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MAX_READS", 0)
    r = agent.AgentRun(make_topic(), articles, {}, cutoff=0)
    assert "budget" in r.read_article(1)["error"]


def google_rss(*items):
    body = "".join(
        f"<item><title>{t} - {src}</title><link>{link}</link><pubDate>{formatdate(NOW - 600)}</pubDate>"
        f'<source url="https://x">{src}</source></item>'
        for t, link, src in items
    )
    return f'<rss version="2.0"><channel><title>G</title>{body}</channel></rss>'


def test_search_adds_new_citable_articles(make_topic, articles, monkeypatch, fake_response):
    monkeypatch.setattr(agent.time, "sleep", lambda s: None)
    urls = []

    def get(url, **kw):
        urls.append(url)
        return fake_response(
            body=google_rss(
                ("Model launch", "https://dup", "Blog"),  # duplicate title: skipped
                ("Model launch confirmed", "https://reuters/1", "Reuters"),
                ("Promo", "https://spam", "PrimeXBT"),  # blocked source: skipped
            )
        )

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(config, "BLOCKED_SOURCES", ["PrimeXBT"])
    result, client = run(
        make_topic(region="IN"),
        articles,
        [[call("search_news", query="model launch")], [publish(("Launch", "Confirmed.", [0, 2]))]],
    )
    assert "q=model+launch" in urls[0] and "gl=IN" in urls[0]
    reply = client.requests[1].contents[-1].parts[0].function_response.response
    assert reply == {"articles": [{"id": 2, "title": "Model launch confirmed", "source": "Reuters", "preferred": True}]}
    assert result.digest == "• *Launch* — Confirmed. [#0] [#2]"
    assert [a.link for a in result.cited] == ["https://news.google.com/rss/articles/abc", "https://reuters/1"]


def test_search_skips_already_posted_stories_and_respects_budget(make_topic, articles, monkeypatch, fake_response):
    monkeypatch.setattr(agent.time, "sleep", lambda s: None)
    monkeypatch.setattr(
        requests, "get", lambda url, **kw: fake_response(body=google_rss(("Old story", "https://old", "Reuters")))
    )
    monkeypatch.setattr(config, "AGENT_MAX_SEARCHES", 1)
    r = agent.AgentRun(make_topic(), list(articles), {"https://old": NOW}, cutoff=NOW - 3600)
    assert r.search_news("x") == {"articles": []}
    assert "budget" in r.search_news("y")["error"]


def test_invalid_publish_gets_feedback_then_valid_bullets_publish(make_topic, articles):
    result, client = run(
        make_topic(),
        articles,
        [
            [publish(("Ghost", "Made up.", [42]))],
            [publish(("Ghost", "Made up.", [42]), ("Real", "Ok.", [1]))],
        ],
    )
    feedback = client.requests[1].contents[-1].parts[0].function_response.response
    assert "Bullet 1" in feedback["error"]
    assert result.digest == "• *Real* — Ok. [#1]"  # second attempt: invalid bullet dropped


def test_headline_markdown_is_stripped_and_story_count_capped(make_topic, articles, monkeypatch):
    monkeypatch.setattr(config, "STORIES_PER_DIGEST", 1)
    result, _ = run(make_topic(), articles, [[publish(("**Bold**", "x", [0]), ("Second", "y", [1]))]])
    assert result.digest == "• *Bold* — x [#0]"


def test_text_reply_is_nudged_and_last_step_forces_publish(make_topic, articles, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MAX_STEPS", 2)
    result, client = run(make_topic(), articles, ["Thinking...", [publish(("Launch", "x", [0]))]])
    assert result.digest
    assert "Call publish_digest" in client.requests[1].contents[-1].parts[0].text
    assert client.requests[0].config.tool_config is None
    forced = client.requests[1].config.tool_config.function_calling_config
    assert forced.allowed_function_names == ["publish_digest"]


def test_raises_when_agent_never_publishes(make_topic, articles, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MAX_STEPS", 2)
    with pytest.raises(RuntimeError, match="did not publish"):
        run(make_topic(), articles, ["hmm", "still thinking"])


def test_switches_model_on_quota_and_keeps_using_it(make_topic, articles, monkeypatch):
    monkeypatch.setattr(config, "MODELS", ["m1", "m2"])
    quota = errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "X"}})
    monkeypatch.setattr(config, "AGENT_MAX_READS", 0)
    result, client = run(make_topic(), articles, [quota, [call("read_article", id=1)], [publish(("A", "b", [1]))]])
    assert [r.model for r in client.requests] == ["m1", "m2", "m2"]


def test_unknown_tool_and_bad_args_return_errors(make_topic, articles):
    r = agent.AgentRun(make_topic(), articles, {}, cutoff=0)
    assert "Unknown tool" in r.dispatch("delete_everything", {})["error"]
    assert "Bad arguments" in r.dispatch("read_article", {"nope": 1})["error"]


def test_extract_text_keeps_paragraphs_and_drops_scripts_and_short_bits():
    page = (
        "<script>var x = '<p>not this paragraph, it is inside a script tag ok</p>';</script>"
        "<p>Short</p><p>A real paragraph with enough words to count as article text &amp; more.</p>"
    )
    assert agent.extract_text(page) == "A real paragraph with enough words to count as article text & more."


@pytest.mark.parametrize("raw", [[1], [1.0], ["1"], ["#1"], ["[#1]"], [" #1 "], 1, "#1"])
def test_parse_ids_accepts_the_forms_models_send(raw):
    assert agent.parse_ids(raw) == [1]


def test_parse_ids_drops_junk():
    assert agent.parse_ids([True, 1.5, "one", None, "#x", {}]) == []


def test_ids_written_as_citations_are_accepted_first_time(make_topic, articles):
    result, client = run(make_topic(), articles, [[publish(("Launch", "Big.", ["#1", "[#0]"]))]])
    assert result.publish_attempts == 1
    assert result.digest == "• *Launch* — Big. [#1] [#0]"


def test_rejection_shows_what_the_model_sent(make_topic, articles):
    result, client = run(
        make_topic(), articles, [[publish(("Launch", "Big.", ["x9"]))], [publish(("Launch", "Big.", [0]))]]
    )
    assert any("got article_ids=['x9']" in t for t in result.trace)
