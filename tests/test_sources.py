import time
from email.utils import formatdate

import requests

from news_digest import config, sources

NOW = time.time()
CUTOFF = NOW - 36 * 3600


def rss(*items):
    body = "".join(
        f"<item><title>{t}</title><link>{link}</link><pubDate>{formatdate(ts)}</pubDate>"
        f"<description>{desc}</description>{extra}</item>"
        for t, link, ts, desc, extra in items
    )
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>Feed</title>{body}</channel></rss>'.encode()


class TestParseFeed:
    def test_outlet_feed_uses_outlet_name_and_clean_summary(self):
        content = rss(("Launch", "https://tc.com/1", NOW - 3600, "&lt;p&gt;Big &amp;amp; new&lt;/p&gt;", ""))
        [a] = sources.parse_feed(content, "TechCrunch", CUTOFF, is_google=False)
        assert (a.title, a.link, a.source, a.description) == ("Launch", "https://tc.com/1", "TechCrunch", "Big & new")

    def test_skips_articles_older_than_cutoff(self):
        content = rss(
            ("New", "https://x/1", NOW - 3600, "", ""),
            ("Old", "https://x/2", NOW - 40 * 3600, "", ""),
        )
        assert [a.title for a in sources.parse_feed(content, "X", CUTOFF, False)] == ["New"]

    def test_google_news_strips_source_suffix_and_ignores_summary(self):
        content = rss(
            ("GLM 5.4 released - Reuters", "https://news.google.com/a", NOW - 60, "GLM 5.4 released",
             '<source url="https://reuters.com">Reuters</source>')
        )
        [a] = sources.parse_feed(content, None, CUTOFF, is_google=True)
        assert (a.title, a.source, a.description) == ("GLM 5.4 released", "Reuters", "")


def test_fetch_rss_skips_failing_feeds(monkeypatch, fake_response):
    monkeypatch.setattr(config, "OUTLET_FEEDS", {"Good": "https://good/feed", "Bad": "https://bad/feed"})
    monkeypatch.setattr(config, "QUERIES", [])

    def get(url, **kw):
        if "bad" in url:
            raise requests.ConnectionError("down")
        return fake_response(body=rss(("Hi", "https://good/1", NOW - 60, "", "")))

    monkeypatch.setattr(requests, "get", get)
    assert [a.source for a in sources.fetch_rss_articles(CUTOFF, sleep=lambda s: None)] == ["Good"]


class TestHackerNews:
    def item(self, **kw):
        return {"type": "story", "title": "New LLM agent", "time": NOW - 60, "score": 50, "id": 1, **kw}

    def test_matches_recent_popular_on_topic_stories(self):
        assert sources.hn_matches(self.item(), CUTOFF)

    def test_rejects_off_topic_old_low_score_dead_or_missing(self):
        assert not sources.hn_matches(self.item(title="Rust compiler news"), CUTOFF)
        assert not sources.hn_matches(self.item(time=NOW - 40 * 3600), CUTOFF)
        assert not sources.hn_matches(self.item(score=3), CUTOFF)
        assert not sources.hn_matches(self.item(dead=True), CUTOFF)
        assert not sources.hn_matches(self.item(type="comment"), CUTOFF)
        assert not sources.hn_matches(None, CUTOFF)

    def test_fetch_builds_articles_and_falls_back_to_hn_link(self, monkeypatch, fake_response):
        items = {
            1: self.item(id=1, url="https://github.com/x"),
            2: self.item(id=2),  # Ask HN: no url
            3: self.item(id=3, title="Unrelated"),
        }

        def get(url, **kw):
            if url.endswith("topstories.json"):
                return fake_response(body="[1, 2, 3, 4]")
            item_id = int(url.rsplit("/", 1)[1].split(".")[0])
            if item_id == 4:
                raise requests.Timeout("slow")
            return fake_response(body=__import__("json").dumps(items[item_id]))

        monkeypatch.setattr(requests, "get", get)
        links = [a.link for a in sources.fetch_hn_articles(CUTOFF)]
        assert links == ["https://github.com/x", "https://news.ycombinator.com/item?id=2"]

    def test_fetch_returns_empty_when_api_down(self, monkeypatch):
        def get(url, **kw):
            raise requests.ConnectionError("down")

        monkeypatch.setattr(requests, "get", get)
        assert sources.fetch_hn_articles(CUTOFF) == []


class TestDescriptions:
    def test_extracts_og_description(self):
        page = '<head><meta property="og:description" content="Fast &amp; open\n model" /></head>'
        assert sources.extract_description(page) == "Fast & open model"

    def test_falls_back_to_meta_description_and_skips_empty(self):
        page = '<meta property="og:description" content=" "><meta name="description" content="Plain">'
        assert sources.extract_description(page) == "Plain"

    def test_skips_google_news_links_without_request(self):
        assert sources.fetch_description("https://news.google.com/rss/articles/abc") == ""

    def test_fetch_description_handles_non_html_and_errors(self, monkeypatch, fake_response):
        responses = {
            "https://pdf": fake_response(headers={"content-type": "application/pdf"}),
            "https://html": fake_response(
                body='<meta name="description" content="Hello">', headers={"content-type": "text/html"}
            ),
        }

        def get(url, **kw):
            if url == "https://err":
                raise requests.ConnectionError("x")
            return responses[url]

        monkeypatch.setattr(requests, "get", get)
        assert sources.fetch_description("https://pdf") == ""
        assert sources.fetch_description("https://err") == ""
        assert sources.fetch_description("https://html") == "Hello"


class TestSelectArticles:
    def test_dedupes_by_title_and_link_keeping_first(self, make_article):
        first = make_article(0, title="Same", link="https://a")
        arts, _ = sources.select_articles(
            [first, make_article(1, title="same", link="https://b"), make_article(2, link="https://a")], {}
        )
        assert arts == [first]

    def test_skips_already_posted_and_counts_them(self, make_article):
        posted = make_article(0, title="Posted")
        arts, repeats = sources.select_articles([posted, make_article(1)], {"posted": NOW})
        assert [a.title for a in arts] == ["Story 1"] and repeats == 1

    def test_ranks_preferred_first_then_newest(self, make_article):
        old_pref = make_article(0, title="Old", source="Reuters", published=NOW - 5000)
        new_other = make_article(1, title="New", source="Blog", published=NOW - 10)
        new_pref = make_article(2, title="Newer", source="The Verge", published=NOW - 100)
        arts, _ = sources.select_articles([new_other, old_pref, new_pref], {})
        assert [a.title for a in arts] == ["Newer", "Old", "New"]
        assert [a.preferred for a in arts] == [True, True, False]

    def test_caps_at_max_articles(self, monkeypatch, make_article):
        monkeypatch.setattr(config, "MAX_ARTICLES", 2)
        arts, _ = sources.select_articles([make_article(i) for i in range(5)], {})
        assert len(arts) == 2


def test_is_preferred_is_case_insensitive_substring():
    assert sources.is_preferred("reuters.com")
    assert sources.is_preferred("TechCrunch")
    assert not sources.is_preferred("Crypto Briefing")
