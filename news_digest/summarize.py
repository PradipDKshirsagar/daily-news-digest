"""Builds the prompt, calls Gemini, validates citations and renders links."""

import html
import re
from datetime import date

from google import genai
from google.genai import errors, types

from . import config, metrics
from .models import Article

CITATION = re.compile(r"\[#(\d+)\]")
# A run of citations, e.g. "[#3] [#7]" or "[#3][#7]", rendered together as one source list
CITATION_RUN = re.compile(r"(?:\s*\[#\d+\])+")
# Grouped citations models sometimes write: [#3, #7] or [#3, 7]
CITATION_LIST = re.compile(r"\[#(\d+(?:\s*,\s*#?\d+)+)\]")


def format_article(i: int, a: Article) -> str:
    return f"[#{i}] {'★ ' if a.preferred else ''}{a.title} ({a.source})" + (
        f"\n      Description: {a.description}" if a.description else ""
    )


def format_articles(articles: list[Article], start: int = 0) -> str:
    return "\n".join(format_article(i, a) for i, a in enumerate(articles, start))


def build_prompt(topic: config.Topic, articles: list[Article], today: date) -> str:
    n = config.STORIES_PER_DIGEST
    article_list = format_articles(articles)
    return f"""
    Today is {today.strftime("%B %d, %Y")}. Below are news articles from the last
    {config.LOOKBACK_HOURS} hours, each with an id like [#3]. Articles marked ★ come from
    preferred, more reputable outlets. Some have a description; the rest have only a title.
    Using ONLY these articles, write a digest about: {topic.name}.
    What matters for this topic: {topic.focus}

    Rules:
    1. Deduplicate stories: if multiple articles cover the same announcement, combine them into one bullet.
    2. Select the top {n} most significant stories relevant to the topic. When stories are
       similarly significant, prefer ★ articles, and cite a ★ article when one covers the story.
    3. Use Slack formatting. Each bullet must be exactly one line:
       • *Headline* — 1–2 sentences explaining why it matters. [#id]
       (single asterisks for bold; cite one or more ids, e.g. [#3] [#7]; never write URLs or source names)
    4. Skip fluff, generic opinion pieces, and off-topic items.
    5. Only state facts supported by an article's title or description. For title-only articles,
       keep the explanation general rather than inventing specifics (numbers, names, claims).
       If fewer than {n} relevant stories exist, list only those.
    6. Output only the bullets, with no introduction or closing remarks.

    Articles:
    {article_list}
    """


def make_client() -> genai.Client:
    return genai.Client(
        http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=4, initial_delay=2, max_delay=30))
    )


def generate(prompt: str, client=None, models: list[str] | None = None) -> str:
    """Calls Gemini, falling back to the next model on 404 (retired) or 429 (quota)."""
    client = client or make_client()
    last_error: Exception = RuntimeError("No models configured")
    for model in models or config.MODELS:
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.2),
            )
            metrics.record_usage(response)
            return response.text or ""
        except errors.ClientError as e:
            if e.code not in (404, 429):
                raise
            print(f"Model {model} unavailable ({e.code}); trying next model.")
            last_error = e
    raise last_error


BULLET_PREFIXES = ("• ", "•", "- ", "* ")
NUMBERED = re.compile(r"^\d{1,2}[.)]\s+")


def normalize_bullet(line: str) -> str | None:
    """Returns the line as '• text', or None if it isn't a bullet or bold headline.
    Also repairs common slips: Markdown **bold**, numbered lines and [#3, #7] citations."""
    if line.startswith("**"):
        return None  # a Markdown heading such as **Top stories**, not a story
    line = line.replace("**", "*")
    line = CITATION_LIST.sub(lambda m: " ".join(f"[#{i.strip().lstrip('#')}]" for i in m.group(1).split(",")), line)
    line = NUMBERED.sub("• ", line)
    for prefix in BULLET_PREFIXES:
        if line.startswith(prefix):
            return "• " + line[len(prefix) :].lstrip()
    # A headline bolded with Slack's single asterisks but no bullet marker
    if line.startswith("*"):
        return "• " + line
    return None


def validate(digest: str, articles: list[Article]) -> tuple[str, list[Article]]:
    """Keeps only bullets that cite at least one real article; drops invalid citations.

    Returns (cleaned digest, cited articles in citation order).
    """
    bullets, cited = [], []
    for raw in digest.splitlines():
        line = normalize_bullet(raw.strip())
        if line is None:
            continue
        ids = [int(i) for i in CITATION.findall(line) if int(i) < len(articles)]
        if not ids:
            print(f"Dropped uncited bullet: {line[:80]}")
            continue
        line = CITATION.sub(lambda m: m.group(0) if int(m.group(1)) < len(articles) else "", line)
        bullets.append(" ".join(line.split()))
        for i in ids:
            if articles[i] not in cited:
                cited.append(articles[i])

    if not bullets:
        raise RuntimeError(f"Model returned no valid cited bullets. Raw output:\n{digest[:500]}")
    return "\n\n".join(bullets), cited


def slack_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def cited_sources(run: str, articles: list[Article]) -> list[Article]:
    """The articles a run of citations points to, one per source name (first wins)."""
    seen, out = set(), []
    for i in CITATION.findall(run):
        a = articles[int(i)]
        if a.source not in seen:
            seen.add(a.source)
            out.append(a)
    return out


def render(digest: str, articles: list[Article], slack: bool) -> str:
    """Replaces each run of [#id] citations with its sources: Slack links joined by ' · '
    (<url|Source> · <url|Source>), or plain 'Source: url' lines."""
    if slack:
        digest = slack_escape(digest)

    def repl(m):
        sources = cited_sources(m.group(0), articles)
        if slack:
            return " " + " · ".join(f"<{a.link}|{slack_escape(a.source).replace('|', '-')}>" for a in sources)
        return "".join(f"\n    {a.source}: {a.link}" for a in sources)

    return CITATION_RUN.sub(repl, digest)


BULLET_LINE = re.compile(r"^•\s*\*(?P<headline>[^*]+)\*\s*(?:—|-)?\s*(?P<summary>.*)$")


def parse_bullets(digest: str) -> list[tuple[str, str, list[int]]]:
    """Splits a validated digest into (headline, summary, cited ids). Lines that are not
    bullets (e.g. "No new relevant news...") come back as ("", text, [])."""
    items = []
    for line in digest.split("\n\n"):
        line = line.strip()
        if not line:
            continue
        ids = [int(i) for i in CITATION.findall(line)]
        text = " ".join(CITATION.sub("", line).split())
        m = BULLET_LINE.match(text)
        if m:
            items.append((m["headline"].strip(), m["summary"].strip(), ids))
        else:
            items.append(("", text, ids))
    return items


def render_html_items(digest: str, articles: list[Article]) -> list[str]:
    """One HTML fragment per story: <b>headline</b> — summary <a>Source</a>, for email."""
    out = []
    for headline, summary, ids in parse_bullets(digest):
        links = " · ".join(
            f'<a href="{html.escape(articles[i].link, quote=True)}">{html.escape(articles[i].source)}</a>'
            for i in dict.fromkeys(ids)
            if i < len(articles)
        )
        if headline:
            body = f"• <b>{html.escape(headline)}</b>"
            if summary:
                body += f" — {html.escape(summary)}"
        else:
            body = html.escape(summary)
        out.append(f"{body} {links}" if links else body)
    return out
