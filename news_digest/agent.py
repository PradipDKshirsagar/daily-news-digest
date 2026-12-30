"""Agent mode: Gemini drives a tool-calling loop to research and publish the digest.

The agent starts from the pre-fetched, ranked article list and can:
  - search_news(query)       find more coverage, e.g. a trusted outlet's version of a story
  - read_article(id)         read an article's text to check details before summarising
  - publish_digest(bullets)  submit the final digest; citations are validated, and errors
                             are returned so the model can correct itself

Budgets cap searches, reads and total steps. On the last step the model is forced to
publish. If the loop fails, main.py falls back to the one-shot pipeline in summarize.py.
"""

import html
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import quote_plus

import requests
from google.genai import errors, types

from . import config, history, metrics, sources, summarize
from .models import Article

TOOLS = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="search_news",
            description=(
                "Search Google News (last few days, topic's region) for more coverage. Use it to "
                "find a trusted outlet's version of a story, or an important story missing from "
                "the list. Returns new articles with ids you can cite."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Search terms"}},
                "required": ["query"],
            },
        ),
        types.FunctionDeclaration(
            name="read_article",
            description=(
                "Read the text of an article by id to verify details before summarising it. "
                "Google News links cannot be read; search for the outlet's own article instead."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {"id": {"type": "integer", "description": "Article id, e.g. 3 for [#3]"}},
                "required": ["id"],
            },
        ),
        types.FunctionDeclaration(
            name="publish_digest",
            description="Publish the final digest. Call exactly once, when research is done.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "bullets": {
                        "type": "array",
                        "description": "The top stories, most significant first",
                        "items": {
                            "type": "object",
                            "properties": {
                                "headline": {"type": "string", "description": "Short headline, no markdown"},
                                "summary": {
                                    "type": "string",
                                    "description": "1-2 sentences on what happened and why it matters",
                                },
                                "article_ids": {
                                    "type": "array",
                                    "items": {"type": "integer"},
                                    "description": "Ids of the articles supporting this bullet",
                                },
                            },
                            "required": ["headline", "summary", "article_ids"],
                        },
                    }
                },
                "required": ["bullets"],
            },
        ),
    ]
)


def system_instruction(topic: config.Topic, today: date) -> str:
    n = config.STORIES_PER_DIGEST
    return f"""You are a news research agent writing the daily "{topic.name}" digest.
Today is {today.strftime("%B %d, %Y")}. What matters for this topic: {topic.focus}

You are given articles from the last {config.LOOKBACK_HOURS} hours, each with an id like [#3].
★ marks preferred, more reputable outlets. Work like an editor:
1. Identify the most significant stories. Merge articles about the same announcement.
2. Research before writing. For a promising story that has only a title, or a claim you are
   unsure of, use read_article. If a story only has a low-quality or Google News source, use
   search_news to find a ★ outlet's coverage. Budget: {config.AGENT_MAX_SEARCHES} searches and
   {config.AGENT_MAX_READS} reads; spend them on the stories most likely to make the digest.
3. Call publish_digest with up to {n} bullets, most significant first.

Rules:
- State only facts supported by an article's title, description or text you read. Never invent
  numbers, names or claims. Keep title-only stories general.
- Every bullet must cite at least one article id. Prefer citing ★ articles when they cover it.
- Skip fluff, generic opinion pieces, promotional content and off-topic items.
- If fewer than {n} stories are relevant, publish fewer."""


PARAGRAPH = re.compile(r"<p[^>]*>(.*?)</p>", re.I | re.S)
STRIP_BLOCKS = re.compile(r"<(script|style|nav|header|footer|aside)[^>]*>.*?</\1>", re.I | re.S)


ARTICLE_ID = re.compile(r"^\[?#?(\d+)\]?$")


def parse_ids(raw) -> list[int]:
    """Article ids as the model sends them: 12, 12.0, "12", "#12" or "[#12]" (the list shows
    ids as [#12], so models sometimes copy that form). Anything else is dropped."""
    if not isinstance(raw, list):
        raw = [raw]
    ids = []
    for v in raw:
        if isinstance(v, bool):
            continue
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        if isinstance(v, str) and (m := ARTICLE_ID.match(v.strip())):
            v = int(m.group(1))
        if isinstance(v, int):
            ids.append(v)
    return ids


def extract_text(page_html: str, limit: int = 2500) -> str:
    """Joins the page's paragraph text, skipping scripts, navigation and very short fragments."""
    body = STRIP_BLOCKS.sub(" ", page_html)
    paragraphs = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", p)).split()) for p in PARAGRAPH.findall(body)]
    return " ".join(p for p in paragraphs if len(p) > 40)[:limit]


@dataclass
class AgentRun:
    """State for one topic's agent loop: the citable article pool, budgets and the result."""

    topic: config.Topic
    articles: list[Article]
    seen: dict[str, float]
    cutoff: float
    searches: int = 0
    reads: int = 0
    publish_attempts: int = 0
    digest: str | None = None
    cited: list[Article] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)

    def log(self, msg: str) -> None:
        self.trace.append(msg)
        print(f"[{self.topic.slug}] {msg}")

    # --- tools ---

    def search_news(self, query: str = "") -> dict:
        if self.searches >= config.AGENT_MAX_SEARCHES:
            return {"error": "Search budget used up. Work with the articles you have."}
        if not query.strip():
            return {"error": "query must not be empty"}
        self.searches += 1
        hl, gl, ceid = config.REGIONS[self.topic.region]
        url = f"https://news.google.com/rss/search?q={quote_plus(query)}+when:2d&hl={hl}&gl={gl}&ceid={ceid}"
        time.sleep(1)  # Google News rate-limits rapid back-to-back requests
        try:
            res = requests.get(url, headers=config.USER_AGENT, timeout=15)
            res.raise_for_status()
        except requests.RequestException as e:
            return {"error": f"Search failed: {e}"}

        found = sources.parse_feed(res.content, None, self.cutoff, is_google=True)
        start = len(self.articles)
        added = self.add_articles(found, limit=10)
        self.log(f"🔎 search_news({query!r}) → {len(added)} new articles")
        return {
            "articles": [
                {"id": start + i, "title": a.title, "source": a.source, "preferred": a.preferred}
                for i, a in enumerate(added)
            ]
        }

    def read_article(self, id: int = -1) -> dict:
        if not 0 <= id < len(self.articles):
            return {"error": f"No article with id {id}"}
        a = self.articles[id]
        if self.reads >= config.AGENT_MAX_READS:
            return {"error": "Read budget used up.", "description": a.description}
        if "news.google.com" in a.link:
            return {
                "error": "Google News links cannot be read. Use search_news to find the outlet's own article.",
                "description": a.description,
            }
        self.reads += 1
        try:
            res = requests.get(a.link, headers=config.USER_AGENT, timeout=10)
            text = extract_text(res.text) if res.ok and "html" in res.headers.get("content-type", "") else ""
        except requests.RequestException:
            text = ""
        self.log(f"📖 read_article(#{id} {a.source}: {a.title[:50]!r}) → {len(text)} chars")
        if not text:
            return {"error": "Could not read this article.", "description": a.description}
        return {"title": a.title, "source": a.source, "text": text}

    def publish_digest(self, bullets: list | None = None) -> dict:
        self.publish_attempts += 1
        bullets = bullets or []
        problems, lines = [], []
        for n, b in enumerate(bullets[: config.STORIES_PER_DIGEST], 1):
            raw_ids = b.get("article_ids", [])
            ids = [i for i in parse_ids(raw_ids) if 0 <= i < len(self.articles)]
            headline = " ".join(str(b.get("headline", "")).replace("*", "").split())
            # No stray Slack bold in the summary; headline bold is added below
            summary = " ".join(str(b.get("summary", "")).replace("*", "").split())
            if not ids or not headline:
                problems.append(
                    f"Bullet {n} ({headline[:40]!r}) has no valid article ids or headline "
                    f"(got article_ids={raw_ids!r:.60})."
                )
                continue
            lines.append(f"• *{headline}* — {summary} " + " ".join(f"[#{i}]" for i in ids))

        # Give the model one chance to fix problems; after that, publish what is valid
        if (problems or not lines) and self.publish_attempts < 2:
            self.log(f"⚠️ publish_digest rejected: {'; '.join(problems) or 'no bullets'}")
            return {"error": "Fix these and call publish_digest again: " + (" ".join(problems) or "no bullets")}
        if not lines:
            raise RuntimeError("Agent published no valid bullets")

        self.digest, self.cited = summarize.validate("\n".join(lines), self.articles)
        self.log(f"📤 publish_digest → {len(lines)} stories")
        return {"status": "published"}

    def add_articles(self, found: list[Article], limit: int = 10) -> list[Article]:
        """Adds up to `limit` search results to the pool, skipping duplicates, blocked sources
        and already-posted stories. New articles get the next ids in order."""
        keys = {a.title.lower() for a in self.articles} | {a.link for a in self.articles}
        preferred = self.topic.preferred_sources + list(self.topic.outlet_feeds)
        added: list[Article] = []
        for a in found:
            if len(added) >= limit:
                break
            if (
                not a.title
                or a.title.lower() in keys
                or a.link in keys
                or history.is_seen(self.seen, a)
                or sources.is_preferred(a.source, config.BLOCKED_SOURCES)
            ):
                continue
            keys.update({a.title.lower(), a.link})
            a.preferred = sources.is_preferred(a.source, preferred)
            self.articles.append(a)
            added.append(a)
        return added

    def dispatch(self, name: str, args: dict) -> dict:
        handlers: dict[str, Callable[..., dict]] = {
            "search_news": self.search_news,
            "read_article": self.read_article,
            "publish_digest": self.publish_digest,
        }
        handler = handlers.get(name)
        if handler is None:
            return {"error": f"Unknown tool {name}"}
        try:
            return handler(**args)
        except TypeError as e:
            return {"error": f"Bad arguments for {name}: {e}"}


class ModelCaller:
    """Calls Gemini, moving to the next model on 404 (retired) or 429 (quota) and staying there."""

    def __init__(self, client, models: list[str]):
        self.client, self.models, self.index = client, models, 0

    def __call__(self, contents, config_):
        while True:
            try:
                response = self.client.models.generate_content(
                    model=self.models[self.index], contents=contents, config=config_
                )
                metrics.record_usage(response)
                return response
            except errors.ClientError as e:
                if e.code not in (404, 429) or self.index + 1 >= len(self.models):
                    raise
                print(f"Model {self.models[self.index]} unavailable ({e.code}); trying next model.")
                self.index += 1


def run_agent(
    topic: config.Topic,
    articles: list[Article],
    seen: dict[str, float],
    client=None,
    today: date | None = None,
    now: float | None = None,
) -> AgentRun:
    """Runs the tool-calling loop. Returns the AgentRun with .digest and .cited set."""
    now = time.time() if now is None else now
    today = today or date.today()
    run = AgentRun(topic, list(articles), seen, cutoff=now - config.LOOKBACK_HOURS * 3600)
    call = ModelCaller(client or summarize.make_client(), config.MODELS)

    def gen_config(force_publish: bool) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=system_instruction(topic, today),
            tools=[TOOLS],
            temperature=0.2,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            tool_config=types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(
                    mode=types.FunctionCallingConfigMode.ANY, allowed_function_names=["publish_digest"]
                )
            )
            if force_publish
            else None,
        )

    contents = [
        types.Content(
            role="user",
            parts=[types.Part(text="Articles:\n" + summarize.format_articles(run.articles))],
        )
    ]
    run.log(f"🤖 agent started with {len(run.articles)} articles")

    for step in range(1, config.AGENT_MAX_STEPS + 1):
        response = call(contents, gen_config(force_publish=step == config.AGENT_MAX_STEPS))
        # Append the model's turn as-is so thought signatures are preserved
        contents.append(response.candidates[0].content)
        calls = response.function_calls or []

        if not calls:
            contents.append(
                types.Content(role="user", parts=[types.Part(text="Call publish_digest with your final bullets.")])
            )
            continue

        results = [
            types.Part.from_function_response(
                name=c.name, response=run.dispatch(c.name, dict(c.args or {})), id=getattr(c, "id", None)
            )
            for c in calls
        ]
        if run.digest is not None:
            run.log(f"✅ done in {step} steps ({run.searches} searches, {run.reads} reads)")
            return run
        contents.append(types.Content(role="user", parts=results))

    raise RuntimeError(f"Agent did not publish within {config.AGENT_MAX_STEPS} steps")
