"""Fetches recent articles from outlet RSS feeds, Google News and Hacker News."""

import calendar
import html
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus

import feedparser
import requests

from . import config, history
from .models import Article

HN_API = "https://hacker-news.firebaseio.com/v0"


def is_preferred(source: str, preferred: list[str]) -> bool:
    s = source.lower()
    return any(p.lower() in s for p in preferred)


def source_key(source: str) -> str:
    """Normalises outlet names so 'The Economic Times' and 'Economic Times' count as one."""
    s = source.lower().strip()
    return s[4:] if s.startswith("the ") else s


def clean_html(text: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def feed_list(topic: config.Topic) -> list[tuple[str, str | None]]:
    """(url, source name), outlets first. None means read the source from each entry."""
    hl, gl, ceid = config.REGIONS[topic.region]
    outlets: list[tuple[str, str | None]] = [(url, name) for name, url in topic.outlet_feeds.items()]
    google: list[tuple[str, str | None]] = [
        (
            f"https://news.google.com/rss/search?q={quote_plus(q)}+when:2d&hl={hl}&gl={gl}&ceid={ceid}",
            None,
        )
        for q in topic.queries
    ]
    return outlets + google


def parse_feed(content: bytes, outlet: str | None, cutoff: float, is_google: bool) -> list[Article]:
    feed = feedparser.parse(content)
    articles = []
    for entry in feed.entries:
        published = entry.get("published_parsed") or entry.get("updated_parsed")
        if not published or calendar.timegm(published) < cutoff:
            continue
        source = outlet or entry.get("source", {}).get("title") or feed.feed.get("title", "")
        title = entry.get("title", "").strip()
        # Google News titles end with " - <Source>"; drop the duplicate
        if source and title.endswith(f" - {source}"):
            title = title[: -len(f" - {source}")]
        # Google News summaries just repeat the title, so only use outlet summaries
        description = "" if is_google else clean_html(entry.get("summary", ""))[:300]
        articles.append(
            Article(
                title=title,
                link=entry.get("link", ""),
                source=source,
                published=calendar.timegm(published),
                description=description,
            )
        )
    return articles


def fetch_rss_articles(topic: config.Topic, cutoff: float, sleep=time.sleep) -> list[Article]:
    articles = []
    for url, outlet in feed_list(topic):
        is_google = "news.google.com" in url
        if is_google:
            sleep(1)  # Google News rate-limits rapid back-to-back requests
        try:
            res = requests.get(url, headers=config.USER_AGENT, timeout=15)
            res.raise_for_status()
        except requests.RequestException as e:
            print(f"Skipping feed {url}: {e}")
            continue
        articles.extend(parse_feed(res.content, outlet, cutoff, is_google))
    return articles


def hn_matches(item: dict | None, cutoff: float, keywords: list[str]) -> bool:
    if not item or item.get("type") != "story" or item.get("dead") or item.get("deleted"):
        return False
    title = item.get("title", "").lower()
    return (
        item.get("time", 0) >= cutoff
        and item.get("score", 0) >= config.HN_MIN_POINTS
        and any(k.lower() in title for k in keywords)
    )


def fetch_hn_articles(keywords: list[str], cutoff: float) -> list[Article]:
    """Keyword-filters Hacker News top stories via the official Firebase API."""
    if not keywords:
        return []
    try:
        ids = requests.get(f"{HN_API}/topstories.json", timeout=10).json()[: config.HN_TOP_N]
    except (requests.RequestException, ValueError) as e:
        print(f"Skipping Hacker News: {e}")
        return []

    def get_item(item_id):
        try:
            return requests.get(f"{HN_API}/item/{item_id}.json", timeout=10).json()
        except (requests.RequestException, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=20) as pool:
        items = list(pool.map(get_item, ids))

    return [
        Article(
            title=item["title"],
            link=item.get("url") or f"https://news.ycombinator.com/item?id={item['id']}",
            source="Hacker News",
            published=item["time"],
        )
        for item in items
        if hn_matches(item, cutoff, keywords)
    ]


META_DESC = re.compile(r'<meta[^>]+(?:property|name)=["\'](?:og:description|description)["\'][^>]*>', re.I)
META_CONTENT = re.compile(r'content=["\']([^"\']*)["\']', re.I)


def extract_description(page_html: str) -> str:
    for tag in META_DESC.findall(page_html):
        m = META_CONTENT.search(tag)
        if m and m.group(1).strip():
            return " ".join(html.unescape(m.group(1)).split())[:300]
    return ""


def fetch_description(url: str) -> str:
    """Returns the page's og/meta description, or '' if unavailable."""
    # Google News links are redirect pages with a generic description, so skip them
    if "news.google.com" in url:
        return ""
    try:
        with requests.get(url, headers=config.USER_AGENT, timeout=8, stream=True) as res:
            if not res.ok or "html" not in res.headers.get("content-type", ""):
                return ""
            head = next(res.iter_content(200_000), b"")
            return extract_description(head.decode(res.encoding or "utf-8", "ignore"))
    except requests.RequestException:
        return ""


def add_descriptions(articles: list[Article]) -> None:
    missing = [a for a in articles if not a.description]
    with ThreadPoolExecutor(max_workers=10) as pool:
        for a, desc in zip(missing, pool.map(fetch_description, [a.link for a in missing]), strict=True):
            a.description = desc


def select_articles(
    candidates: list[Article], seen: dict[str, float], preferred: list[str]
) -> tuple[list[Article], int]:
    """Dedupes, drops blocked and already-posted stories, ranks preferred outlets first then
    newest, and caps each outlet at MAX_PER_SOURCE.

    Returns (articles capped at MAX_ARTICLES, number skipped as already posted).
    """
    keys, articles, repeats = set(), [], 0
    for a in candidates:
        if not a.title or is_preferred(a.source, config.BLOCKED_SOURCES):
            continue
        if history.is_seen(seen, a):
            repeats += 1
            continue
        if a.title.lower() in keys or a.link in keys:
            continue
        keys.update({a.title.lower(), a.link})
        a.preferred = is_preferred(a.source, preferred)
        articles.append(a)

    articles.sort(key=lambda a: (not a.preferred, -a.published))
    per_source: dict[str, int] = {}
    capped = []
    for a in articles:
        key = source_key(a.source)
        per_source[key] = per_source.get(key, 0) + 1
        if per_source[key] <= config.MAX_PER_SOURCE:
            capped.append(a)
    return capped[: config.MAX_ARTICLES], repeats


def collect_articles(topic: config.Topic, seen: dict[str, float], now: float | None = None) -> list[Article]:
    now = time.time() if now is None else now
    cutoff = now - config.LOOKBACK_HOURS * 3600
    candidates = fetch_rss_articles(topic, cutoff) + fetch_hn_articles(topic.hn_keywords, cutoff)
    # Outlets with a configured feed were chosen deliberately, so they count as preferred too
    preferred = topic.preferred_sources + list(topic.outlet_feeds)
    articles, repeats = select_articles(candidates, seen, preferred)
    if repeats:
        print(f"Skipped {repeats} articles already posted in the last {config.HISTORY_DAYS} days.")
    add_descriptions(articles)
    return articles
