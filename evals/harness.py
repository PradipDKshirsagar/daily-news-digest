"""Evaluation harness: agent mode vs the single-call pipeline, on the same frozen inputs.

1. snapshot  Fetch each topic's candidate articles once and save them (evals/data/<date>/).
2. run       For every topic, write the digest in each mode from the same snapshot. Every web
             request (the agent's searches and reads, and the evidence pages the judge sees) goes
             through a record/replay cassette, so a re-run sees exactly the same web.
3. judge     A separate Gemini call scores each story, with the same evidence for both modes
             (the cited articles' title, description and page text):
               relevance 1-5  how well it fits the topic's focus
               grounded       yes / partial / no: is every claim supported by the cited articles?
             It also counts stories that duplicate another story in the same digest.

Deterministic metrics come from code, not the judge: stories, share citing a trusted outlet,
distinct outlets, first-try valid citations, tool calls, tokens and time.
"""

import json
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

import requests
from google.genai import types

from news_digest import agent, config, metrics, sources, summarize
from news_digest.config import Topic
from news_digest.models import Article

MODES = ("agent", "pipeline")
JUDGE_MODELS = config.MODELS[::-1]  # the stronger model judges first
EVIDENCE_CHARS = 1500
MAX_BODY = 200_000


# --- snapshots ---


def save_snapshot(directory: Path, topic: Topic, articles: list[Article], now: float) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{topic.slug}.json"
    data = {"now": now, "topic": asdict(topic), "articles": [asdict(a) for a in articles]}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def load_snapshot(path: Path) -> tuple[Topic, list[Article], float]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Topic(**data["topic"]), [Article(**a) for a in data["articles"]], data["now"]


# --- record/replay of web requests ---


class CassetteResponse:
    def __init__(self, entry: dict):
        self.status_code = entry["status"]
        self.headers = {"content-type": entry["content_type"]}
        self.text = entry["body"]
        self.content = self.text.encode()
        self.encoding = "utf-8"

    @property
    def ok(self):
        return self.status_code < 400

    def raise_for_status(self):
        if not self.ok:
            raise requests.HTTPError(f"{self.status_code} error")


class Cassette:
    """Replays recorded responses by URL; records new ones when `record` is on. HTML pages are
    stored as their extracted paragraph text only (what the agent would read), not the page."""

    def __init__(self, path: Path, record: bool = True, real_get=None):
        self.path, self.record = path, record
        self.real_get = real_get or requests.get
        self.entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def get(self, url, *args, **kwargs):
        if url not in self.entries:
            if not self.record:
                raise requests.ConnectionError(f"not in cassette: {url}")
            try:
                res = self.real_get(url, *args, **kwargs)
                ctype = res.headers.get("content-type", "")
                body = res.text
                if "html" in ctype:
                    body = f"<html><p>{agent.extract_text(body, 4000)}</p></html>"
                entry = {"status": res.status_code, "content_type": ctype, "body": body[:MAX_BODY]}
            except requests.RequestException as e:
                entry = {"status": 599, "content_type": "", "body": str(e)[:300]}
            self.entries[url] = entry
        return CassetteResponse(self.entries[url])

    def page_text(self, url: str) -> str:
        entry = self.entries.get(url) or {}
        return (
            agent.extract_text(entry.get("body", ""), EVIDENCE_CHARS) if "html" in entry.get("content_type", "") else ""
        )

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.entries, ensure_ascii=False), encoding="utf-8")


@contextmanager
def patched_requests(cassette: Cassette):
    original = requests.get
    requests.get = cassette.get
    try:
        yield
    finally:
        requests.get = original


# --- writing digests ---


@dataclass
class DigestResult:
    slug: str
    mode: str
    stories: list[dict] = field(default_factory=list)  # headline, summary, sources [{name,url,preferred}]
    first_try_valid: bool = True
    searches: int = 0
    reads: int = 0
    model_calls: int = 0
    tokens: int = 0
    seconds: float = 0.0
    error: str = ""
    judge: dict = field(default_factory=dict)


def stories_from(digest: str, articles: list[Article]) -> list[dict]:
    out = []
    for headline, summary, ids in summarize.parse_bullets(digest):
        if not headline:
            continue
        cited = [articles[i] for i in dict.fromkeys(ids) if i < len(articles)]
        out.append(
            {
                "headline": headline,
                "summary": summary,
                "sources": [
                    {
                        "name": a.source,
                        "url": a.link,
                        "preferred": a.preferred,
                        "title": a.title,
                        "description": a.description,
                    }
                    for a in cited
                ],
            }
        )
    return out


def write(topic: Topic, articles: list[Article], now: float, mode: str, client) -> DigestResult:
    result = DigestResult(topic.slug, mode)
    m = metrics.TopicMetrics("eval", topic.slug, topic.name)
    metrics.set_current(m)
    t0 = time.monotonic()
    today = datetime.fromtimestamp(now, UTC).date()
    try:
        if mode == "agent":
            run = agent.run_agent(topic, list(articles), {}, client=client, today=today, now=now)
            result.stories = stories_from(run.digest or "", run.articles)
            result.first_try_valid = run.publish_attempts == 1
            result.searches, result.reads = run.searches, run.reads
        else:
            raw = summarize.generate(summarize.build_prompt(topic, articles, today), client)
            raw_bullets = sum(1 for line in raw.splitlines() if summarize.normalize_bullet(line.strip()))
            digest, _ = summarize.validate(raw, articles)
            result.stories = stories_from(digest, articles)
            result.first_try_valid = len(result.stories) == raw_bullets
    except Exception as e:
        result.error = f"{type(e).__name__}: {str(e)[:200]}"
    finally:
        result.seconds = round(time.monotonic() - t0, 1)
        result.model_calls, result.tokens = m.model_calls, m.prompt_tokens + m.output_tokens
        metrics.set_current(None)
    return result


# --- judging ---

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "stories": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "relevance": {"type": "integer", "minimum": 1, "maximum": 5},
                    "grounded": {"type": "string", "enum": ["yes", "partial", "no"]},
                    "reason": {"type": "string"},
                },
                "required": ["n", "relevance", "grounded"],
            },
        },
        "duplicates": {"type": "integer", "minimum": 0},
    },
    "required": ["stories", "duplicates"],
}


def judge_prompt(topic: Topic, stories: list[dict], page_text) -> str:
    parts = [
        "You are a strict news editor grading a daily digest. For each story give:",
        "- relevance (1-5): how well it fits the topic focus and how important it is (5 = must-read).",
        "- grounded: 'yes' if every claim in the headline and summary is supported by the cited "
        "articles below, 'partial' if some details are not supported, 'no' if the main claim is not.",
        "Also count 'duplicates': stories that cover the same event as an earlier story in this digest.",
        f"\nTopic: {topic.name}\nFocus: {topic.focus or 'the most important news on this topic'}\n",
    ]
    for n, s in enumerate(stories, 1):
        parts.append(f"Story {n}: {s['headline']} — {s['summary']}")
        for src in s["sources"]:
            text = page_text(src["url"])
            parts.append(f"  Cited: {src['title']} ({src['name']})")
            if src.get("description"):
                parts.append(f"    Description: {src['description'][:500]}")
            if text:
                parts.append(f"    Article text: {text}")
    return "\n".join(parts)


def judge(topic: Topic, result: DigestResult, client, page_text) -> dict:
    if not result.stories:
        return {}
    cfg = types.GenerateContentConfig(
        temperature=0, response_mime_type="application/json", response_json_schema=JUDGE_SCHEMA
    )
    caller = agent.ModelCaller(client, JUDGE_MODELS)
    try:
        response = caller(judge_prompt(topic, result.stories, page_text), cfg)
        data = json.loads(response.text or "{}")
        scores = {s["n"]: s for s in data.get("stories", []) if isinstance(s, dict) and "n" in s}
        return {
            "stories": [scores.get(n) for n in range(1, len(result.stories) + 1)],
            "duplicates": int(data.get("duplicates", 0)),
            "model": caller.models[caller.index],
        }
    except Exception as e:
        return {"error": f"{type(e).__name__}: {str(e)[:200]}"}


# --- scoring ---


def mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 2) if values else None


def share(flags) -> float | None:
    flags = list(flags)
    return round(100 * sum(flags) / len(flags), 1) if flags else None


def aggregate(results: list[DigestResult]) -> dict:
    """Per-mode summary over all topics."""
    stories = [s for r in results for s in r.stories]
    scores = [s for r in results for s in (r.judge.get("stories") or []) if s]
    done = [r for r in results if not r.error]
    return {
        "digests": len(results),
        "errors": len(results) - len(done),
        "stories": len(stories),
        "relevance": mean(s.get("relevance") for s in scores),
        "grounded_yes_pct": share(s.get("grounded") == "yes" for s in scores),
        "grounded_no_pct": share(s.get("grounded") == "no" for s in scores),
        "duplicates": sum(r.judge.get("duplicates", 0) for r in results),
        "trusted_source_pct": share(any(src["preferred"] for src in s["sources"]) for s in stories),
        "outlets_per_digest": mean(len({src["name"] for s in r.stories for src in s["sources"]}) for r in done),
        "first_try_valid_pct": share(r.first_try_valid for r in done),
        "tool_calls_per_digest": mean(r.searches + r.reads for r in done),
        "tokens_per_digest": mean(r.tokens for r in done),
        "seconds_per_digest": mean(r.seconds for r in done),
        "judged_stories": len(scores),
        "judge_models": dict(Counter(r.judge["model"] for r in results if r.judge.get("model"))),
    }


ROWS = [
    ("Relevance (judge, 1–5)", "relevance", "{}"),
    ("Fully grounded stories (judge)", "grounded_yes_pct", "{}%"),
    ("Unsupported stories (judge)", "grounded_no_pct", "{}%"),
    ("Duplicate stories (judge)", "duplicates", "{}"),
    ("Stories citing a trusted outlet", "trusted_source_pct", "{}%"),
    ("Distinct outlets per digest", "outlets_per_digest", "{}"),
    ("Valid citations on first try", "first_try_valid_pct", "{}%"),
    ("Stories published", "stories", "{}"),
    ("Tool calls per digest", "tool_calls_per_digest", "{}"),
    ("Tokens per digest", "tokens_per_digest", "{:,.0f}"),
    ("Seconds per digest", "seconds_per_digest", "{}"),
    ("Errors", "errors", "{}"),
]


def fmt(template: str, value) -> str:
    return "–" if value is None else template.format(value)


def markdown(summary: dict, day: str, topics: list[str]) -> str:
    modes = list(summary)
    lines = [
        f"### Agent vs single-call pipeline · {day}",
        "",
        f"{len(topics)} topics ({', '.join(topics)}), same article snapshot and recorded web for both modes.",
        "",
        "| Metric | " + " | ".join(modes) + " |",
        "|---|" + "--:|" * len(modes),
    ]
    for label, key, template in ROWS:
        lines.append(f"| {label} | " + " | ".join(fmt(template, summary[m].get(key)) for m in modes) + " |")
    judges: Counter[str] = Counter()
    for m in modes:
        judges.update(summary[m].get("judge_models") or {})
    if judges:
        lines += ["", "Judged by: " + ", ".join(f"{model} ({n} digests)" for model, n in judges.most_common())]
    return "\n".join(lines) + "\n"


# --- orchestration ---


def snapshot(topics: list[Topic], out_dir: Path, now: float | None = None) -> list[Path]:
    now = time.time() if now is None else now
    paths = []
    for topic in topics:
        articles = sources.collect_articles(topic, {}, now)
        print(f"[{topic.slug}] snapshot: {len(articles)} articles")
        paths.append(save_snapshot(out_dir, topic, articles, now))
    return paths


def evaluate(data_dir: Path, client, modes=MODES, record: bool = True, judge_client=None) -> dict:
    """Runs every mode on every snapshot in data_dir, judges the results, and returns
    {"date", "topics", "summary": {mode: aggregate}, "results": [...]}."""
    judge_client = judge_client or client
    cassette = Cassette(data_dir / "cassette.json", record=record)
    results = []
    snaps = sorted(p for p in data_dir.glob("*.json") if p.name != "cassette.json")
    topics = []
    with patched_requests(cassette):
        for path in snaps:
            topic, articles, now = load_snapshot(path)
            topics.append(topic.slug)
            for mode in modes:
                r = write(topic, [Article(**asdict(a)) for a in articles], now, mode, client)
                for s in r.stories:  # record the judge's evidence pages for both modes alike
                    for src in s["sources"]:
                        if "news.google.com" not in src["url"]:
                            cassette.get(src["url"], headers=config.USER_AGENT, timeout=10)
                r.judge = judge(topic, r, judge_client, cassette.page_text)
                print(
                    f"[{topic.slug}] {mode}: {len(r.stories)} stories, judge "
                    f"{'error' if 'error' in r.judge else 'ok'}{', ' + r.error if r.error else ''}"
                )
                results.append(r)
    cassette.save()
    day = data_dir.name
    return {
        "date": day,
        "topics": topics,
        "summary": {m: aggregate([r for r in results if r.mode == m]) for m in modes},
        "results": [asdict(r) for r in results],
    }


def today_dir(base: Path) -> Path:
    return base / date.today().isoformat()
