import json
import time
from types import SimpleNamespace

import pytest
import requests
from google.genai import types

from evals import harness

NOW = time.time()


class FakeGemini:
    """Answers like the agent (publish_digest call), the pipeline (bullets) or the judge (JSON),
    depending on the request's config."""

    def __init__(self, agent_turns=None, pipeline_text="", judge=None):
        self.agent_turns = list(agent_turns or [])
        self.pipeline_text, self.judge_reply = pipeline_text, judge
        self.models = self
        self.judge_prompts = []

    def generate_content(self, model, contents, config):
        usage = SimpleNamespace(prompt_token_count=100, candidates_token_count=10, thoughts_token_count=0)
        if getattr(config, "response_mime_type", None) == "application/json":
            self.judge_prompts.append(contents)
            return SimpleNamespace(text=json.dumps(self.judge_reply), usage_metadata=usage)
        if getattr(config, "tools", None):
            calls = self.agent_turns.pop(0)
            content = types.Content(role="model", parts=[types.Part(function_call=c) for c in calls])
            return SimpleNamespace(
                candidates=[SimpleNamespace(content=content)], function_calls=calls, usage_metadata=usage
            )
        return SimpleNamespace(text=self.pipeline_text, usage_metadata=usage)


def publish(*bullets):
    return [
        types.FunctionCall(
            name="publish_digest",
            args={"bullets": [{"headline": h, "summary": s, "article_ids": ids} for h, s, ids in bullets]},
        )
    ]


@pytest.fixture
def snap(tmp_path, make_topic, make_article):
    topic = make_topic(slug="tech", name="Tech", focus="Indian tech")
    arts = [
        make_article(0, title="UPI rules", source="Mint", preferred=True, description="RBI sets rules"),
        make_article(1, title="Startup raises", source="Blog"),
    ]
    harness.save_snapshot(tmp_path / "2026-12-30", topic, arts, NOW)
    return tmp_path / "2026-12-30", topic, arts


def page(text):
    return SimpleNamespace(
        status_code=200,
        headers={"content-type": "text/html"},
        text=f"<html><nav><p>{'menu ' * 20}</p></nav><p>{text}</p></html>",
    )


def test_snapshot_round_trip(snap):
    data_dir, topic, arts = snap
    t, a, now = harness.load_snapshot(data_dir / "tech.json")
    assert t == topic and a == arts and now == NOW


def test_cassette_records_text_only_then_replays_without_network(tmp_path):
    calls = []

    def real_get(url, **kw):
        calls.append(url)
        return page("The article body is long enough to count as a real paragraph of text.")

    c = harness.Cassette(tmp_path / "c.json", real_get=real_get)
    first = c.get("https://a.com/x", timeout=1)
    assert "menu" not in first.text and "article body" in first.text  # navigation stripped
    c.get("https://a.com/x")
    assert calls == ["https://a.com/x"]
    c.save()

    replay = harness.Cassette(tmp_path / "c.json", record=False, real_get=lambda *a, **k: pytest.fail("network"))
    assert replay.get("https://a.com/x").text == first.text
    assert "article body" in replay.page_text("https://a.com/x")
    with pytest.raises(requests.ConnectionError):
        replay.get("https://a.com/new")


def test_cassette_records_network_errors_as_failed_responses(tmp_path):
    def boom(url, **kw):
        raise requests.ConnectionError("down")

    res = harness.Cassette(tmp_path / "c.json", real_get=boom).get("https://a.com")
    assert not res.ok and res.status_code == 599


def test_agent_self_correction_is_not_first_try_valid(snap):
    _, topic, arts = snap
    client = FakeGemini(agent_turns=[publish(("Bad", "x", [99])), publish(("UPI rules", "RBI sets rules.", [0]))])
    r = harness.write(topic, arts, NOW, "agent", client)
    assert r.error == "" and not r.first_try_valid
    assert r.stories[0]["headline"] == "UPI rules"
    assert r.stories[0]["sources"][0]["preferred"] is True
    assert (r.model_calls, r.tokens) == (2, 220)


def test_pipeline_dropping_an_uncited_bullet_is_not_first_try_valid(snap):
    _, topic, arts = snap
    client = FakeGemini(pipeline_text="• *UPI rules* — RBI sets rules. [#0]\n• *Uncited* — no id.")
    r = harness.write(topic, arts, NOW, "pipeline", client)
    assert len(r.stories) == 1 and not r.first_try_valid


def test_errors_are_recorded_not_raised(snap):
    _, topic, arts = snap
    r = harness.write(topic, arts, NOW, "pipeline", FakeGemini(pipeline_text="nothing useful"))
    assert r.error.startswith("RuntimeError") and r.stories == []


def test_judge_scores_by_story_number_and_sees_evidence(snap):
    _, topic, arts = snap
    r = harness.write(
        topic,
        arts,
        NOW,
        "pipeline",
        FakeGemini(pipeline_text="• *UPI rules* — RBI sets rules. [#0]\n• *Startup* — raises. [#1]"),
    )
    client = FakeGemini(
        judge={
            "stories": [{"n": 2, "relevance": 2, "grounded": "partial"}, {"n": 1, "relevance": 5, "grounded": "yes"}],
            "duplicates": 0,
        }
    )
    j = harness.judge(topic, r, client, lambda url: "Full text from the page" if url.endswith("/0") else "")
    assert [s["relevance"] for s in j["stories"]] == [5, 2]
    assert j["model"] == harness.JUDGE_MODELS[0]
    prompt = client.judge_prompts[0]
    assert "Focus: Indian tech" in prompt and "Full text from the page" in prompt and "RBI sets rules" in prompt


def test_judge_failure_is_reported(snap):
    _, topic, arts = snap
    r = harness.DigestResult("tech", "pipeline", stories=[{"headline": "A", "summary": "", "sources": []}])
    client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **k: SimpleNamespace(text="not json")))
    assert "error" in harness.judge(topic, r, client, lambda u: "")


def test_aggregate_and_markdown():
    def src(name, preferred):
        return {"name": name, "url": "u", "preferred": preferred, "title": "t", "description": ""}

    a = harness.DigestResult(
        "t1",
        "agent",
        stories=[
            {"headline": "A", "summary": "", "sources": [src("Mint", True)]},
            {"headline": "B", "summary": "", "sources": [src("Blog", False), src("Mint", True)]},
        ],
        searches=1,
        reads=2,
        tokens=1000,
        seconds=3.0,
        first_try_valid=False,
        judge={"stories": [{"relevance": 5, "grounded": "yes"}, {"relevance": 3, "grounded": "no"}], "duplicates": 1},
    )
    failed = harness.DigestResult("t2", "agent", error="RuntimeError: x")
    s = harness.aggregate([a, failed])
    assert s["relevance"] == 4.0 and s["grounded_yes_pct"] == 50.0 and s["grounded_no_pct"] == 50.0
    assert s["trusted_source_pct"] == 100.0 and s["outlets_per_digest"] == 2
    assert s["first_try_valid_pct"] == 0.0 and s["tool_calls_per_digest"] == 3 and s["errors"] == 1
    md = harness.markdown({"agent": s, "pipeline": harness.aggregate([])}, "2026-12-30", ["t1", "t2"])
    assert "| Relevance (judge, 1–5) | 4.0 | – |" in md
    assert "| Tokens per digest | 1,000 | – |" in md
    a.judge["model"] = "judge-x"
    s2 = harness.aggregate([a])
    assert s2["judge_models"] == {"judge-x": 1}
    assert "Judged by: judge-x (1 digests)" in harness.markdown({"agent": s2}, "d", ["t1"])


def test_evaluate_runs_both_modes_and_records_judge_evidence(snap, monkeypatch):
    data_dir, _, _ = snap
    fetched = []
    monkeypatch.setattr(requests, "get", lambda url, **kw: fetched.append(url) or page("Evidence text " * 10))
    client = FakeGemini(
        agent_turns=[publish(("UPI rules", "RBI sets rules.", [0]))],
        pipeline_text="• *UPI rules* — RBI sets rules. [#0]",
        judge={"stories": [{"n": 1, "relevance": 4, "grounded": "yes"}], "duplicates": 0},
    )
    report = harness.evaluate(data_dir, client)
    assert report["topics"] == ["tech"] and set(report["summary"]) == {"agent", "pipeline"}
    assert report["summary"]["agent"]["relevance"] == 4.0
    assert fetched == ["https://example.com/0"]  # fetched once, then replayed for the second mode
    assert "https://example.com/0" in json.loads((data_dir / "cassette.json").read_text())


def test_cli_snapshot_and_run(tmp_path, monkeypatch, make_article):
    from evals import __main__ as cli

    monkeypatch.setattr(cli, "DATA", tmp_path / "data")
    monkeypatch.setattr(cli, "RESULTS", tmp_path / "results")
    config_file = tmp_path / "default.yaml"
    config_file.write_text("topics: [{name: Tech, slug: tech, queries: [x]}]\n")
    monkeypatch.setattr(harness.sources, "collect_articles", lambda topic, seen, now: [make_article(0)])
    cli.main(["snapshot", "-c", str(config_file)])
    [day] = (tmp_path / "data").iterdir()
    assert (day / "tech.json").exists()

    fake = {"summary": {"agent": harness.aggregate([])}, "date": day.name, "topics": ["tech"], "results": []}
    monkeypatch.setattr(cli.summarize, "make_client", lambda: None)
    monkeypatch.setattr(harness, "evaluate", lambda data_dir, client, record=True: fake)
    cli.main(["run"])
    assert (tmp_path / "results" / f"{day.name}.md").exists()
    assert json.loads((tmp_path / "results" / f"{day.name}.json").read_text())["topics"] == ["tech"]


def test_cli_run_without_snapshot_explains(tmp_path, monkeypatch):
    from evals import __main__ as cli

    (tmp_path / "data").mkdir()
    monkeypatch.setattr(cli, "DATA", tmp_path / "data")
    with pytest.raises(SystemExit, match="No snapshot found"):
        cli.main(["run"])
