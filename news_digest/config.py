"""Built-in topics (usable as presets in user configs) and global settings.

Users choose their own topics in configs/<name>.yaml; see news_digest/user_config.py.
"""

from dataclasses import dataclass, field
from pathlib import Path

# Google News region settings: (hl, gl, ceid)
REGIONS = {
    "US": ("en-US", "US", "US:en"),
    "IN": ("en-IN", "IN", "IN:en"),
    "IN-MR": ("mr", "IN", "IN:mr"),  # Marathi edition: best coverage for Maharashtra news
    "GB": ("en-GB", "GB", "GB:en"),
}


@dataclass(frozen=True)
class Topic:
    slug: str  # Used on the command line, in history file names and webhook env var names
    name: str  # Shown in the Slack header and given to the model
    focus: str  # Tells the model what counts as significant for this topic
    queries: list[str]  # Google News search queries
    # Outlets' own feeds: direct links plus summaries. Fetched first, so when Google News
    # carries the same headline the outlet's version is kept.
    outlet_feeds: dict[str, str]
    # Outlets to favour, matched case-insensitively as a substring of the source name.
    # Outlets in outlet_feeds are always favoured too.
    preferred_sources: list[str]
    region: str = "US"  # Google News region, a key of REGIONS
    # Hacker News top stories are included if the title contains one of these.
    # Leave empty to skip Hacker News (it is mostly relevant to tech topics).
    hn_keywords: list[str] = field(default_factory=list)

    @property
    def webhook_env(self) -> str:
        """Per-topic Slack webhook env var; SLACK_WEBHOOK_URL is used if it is unset."""
        return f"SLACK_WEBHOOK_URL_{self.slug.upper()}"


TOPICS = [
    Topic(
        slug="ai",
        name="AI agents and open-source LLMs",
        focus="Model and agent releases, open-weight models, major research, funding, "
        "and policy affecting AI agents or open-source LLMs.",
        queries=["AI agents", "open-source LLM", "open weights model"],
        outlet_feeds={
            "TechCrunch": "https://techcrunch.com/category/artificial-intelligence/feed/",
            "The Verge": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
            "Ars Technica": "https://arstechnica.com/ai/feed/",
            "The Decoder": "https://the-decoder.com/feed/",
            "MIT Technology Review": "https://www.technologyreview.com/topic/artificial-intelligence/feed",
            "The Register": "https://www.theregister.com/software/ai_ml/headlines.atom",
            "Wired": "https://www.wired.com/feed/tag/ai/latest/rss",
            "Hugging Face": "https://huggingface.co/blog/feed.xml",
        },
        preferred_sources=[
            "Reuters",
            "Bloomberg",
            "Associated Press",
            "Financial Times",
            "The Verge",
            "TechCrunch",
            "Wired",
            "Ars Technica",
            "VentureBeat",
            "MIT Technology Review",
            "The Information",
            "Axios",
            "CNBC",
            "The New York Times",
            "The Register",
            "ZDNet",
            "InfoWorld",
            "Hugging Face",
            "Hacker News",
        ],
        hn_keywords=["agent", "llm", "open-source", "open source", "open weight", "open-weight"],
    ),
    Topic(
        slug="crypto",
        name="Crypto",
        focus="Significant moves in Bitcoin, Ethereum and major tokens with their causes, "
        "regulation and enforcement, ETFs and institutional adoption, major hacks, and "
        "protocol upgrades. Skip price predictions, sponsored and promotional content.",
        queries=["bitcoin", "ethereum", "crypto regulation", "crypto ETF"],
        outlet_feeds={
            "CryptoSlate": "https://cryptoslate.com/feed/",
            "Cointelegraph": "https://cointelegraph.com/rss",
            "Decrypt": "https://decrypt.co/feed",
            "The Block": "https://www.theblock.co/rss.xml",
            "Bitcoin Magazine": "https://bitcoinmagazine.com/.rss/full/",
        },
        preferred_sources=[
            "Reuters",
            "Bloomberg",
            "CoinDesk",
            "The Block",
            "Decrypt",
            "Financial Times",
            "Wall Street Journal",
            "CNBC",
        ],
    ),
    Topic(
        slug="india",
        name="Indian markets",
        focus="Sensex and Nifty moves with their drivers, RBI and SEBI decisions, government "
        "economic policy, rupee, FII/DII flows, major company results, deals and IPOs. "
        "Skip individual stock tips and buy/sell recommendations.",
        queries=["Sensex Nifty", "RBI policy", "SEBI", "Indian stock market"],
        outlet_feeds={
            "Economic Times": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
            "Mint": "https://www.livemint.com/rss/markets",
            "Business Standard": "https://www.business-standard.com/rss/markets-106.rss",
            "Hindu BusinessLine": "https://www.thehindubusinessline.com/markets/feeder/default.rss",
            "Moneycontrol": "https://www.moneycontrol.com/rss/marketreports.xml",
        },
        preferred_sources=[
            "Reuters",
            "Bloomberg",
            "Economic Times",
            "Mint",
            "Business Standard",
            "Hindu BusinessLine",
            "Moneycontrol",
            "Financial Express",
            "CNBC-TV18",
        ],
        region="IN",
    ),
    Topic(
        slug="mpsc",
        name="MPSC exams",
        focus="News for MPSC (Maharashtra Public Service Commission) aspirants: recruitment "
        "notifications and vacancies, application dates and eligibility, exam schedules and "
        "timetable changes, admit cards, answer keys, results and cut-offs, syllabus or exam "
        "pattern changes, and court cases, protests or government decisions affecting MPSC "
        "exams. Skip unrelated politics, coaching-class ads, and other states' exams. Many "
        "articles are in Marathi; write the digest in English.",
        queries=["MPSC", "एमपीएससी", "MPSC भरती", "MPSC निकाल"],
        outlet_feeds={},  # General education feeds are mostly off-topic; Google News is targeted
        preferred_sources=[
            "Loksatta",
            "Maharashtra Times",
            "Lokmat",
            "Sakal",
            "Saamana",
            "Pudhari",
            "NDTV Marathi",
            "ABP Majha",
            "TV9 Marathi",
            "Hindustan Times",
            "Times of India",
            "Indian Express",
            "Free Press Journal",
        ],
        region="IN-MR",
    ),
    Topic(
        slug="global",
        name="Global finance",
        focus="Central bank decisions and signals, major index moves, bonds and yields, "
        "currencies, oil and commodities, key macro data (inflation, jobs, GDP), and major "
        "corporate or banking news with market impact. Skip personal finance advice.",
        queries=["Federal Reserve", "global markets stocks", "bond yields", "oil prices"],
        outlet_feeds={
            "MarketWatch": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
            "Wall Street Journal": "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain",
            "Financial Times": "https://www.ft.com/markets?format=rss",
            "CNBC": "https://www.cnbc.com/id/10000664/device/rss/rss.html",
        },
        preferred_sources=[
            "Reuters",
            "Bloomberg",
            "Financial Times",
            "Wall Street Journal",
            "CNBC",
            "Associated Press",
            "The Economist",
            "MarketWatch",
            "Barron's",
        ],
    ),
]

# Tried in order; the next model is used if one is unavailable or out of quota.
MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]

# "agent": Gemini researches with tools (search, read) before publishing; falls back to
# "pipeline" (a single summarisation call) if the agent fails. Override with --pipeline.
MODE = "agent"
AGENT_MAX_STEPS = 8  # Model calls per topic, including the final publish
AGENT_MAX_SEARCHES = 3
AGENT_MAX_READS = 6

# 36h rather than 24h so a late or skipped run leaves no gap; history prevents repeats.
LOOKBACK_HOURS = 36
MAX_ARTICLES = 60  # Cap on articles sent to the model per topic
MAX_PER_SOURCE = 12  # Keeps one prolific outlet from crowding out the rest
# Sources dropped for every topic (matched case-insensitively as a substring):
# exchange/vendor blogs, promotional and low-quality aggregators.
BLOCKED_SOURCES = ["PrimeXBT", "OG Prediction Markets", "BigGo", "OpenTools", "news.lavx.hu"]
STORIES_PER_DIGEST = 5

HN_MIN_POINTS = 20
HN_TOP_N = 200  # How many HN top stories to scan

# Each top-level *.yaml file here is one user's digests (configs/examples/ is never run).
CONFIG_DIR = Path(__file__).resolve().parent.parent / "configs"

# Preferred outlets for custom topics that don't list their own.
DEFAULT_PREFERRED_SOURCES = [
    "Reuters",
    "Bloomberg",
    "Associated Press",
    "BBC",
    "The Guardian",
    "Financial Times",
    "The New York Times",
    "Wall Street Journal",
    "CNBC",
    "Al Jazeera",
    "The Hindu",
    "Indian Express",
    "Hindustan Times",
    "Times of India",
    "Economic Times",
    "Mint",
]

HISTORY_DIR = Path(__file__).resolve().parent.parent / "history"
HISTORY_DAYS = 7  # Stories posted within this many days are not repeated

USER_AGENT = {"User-Agent": "Mozilla/5.0 (compatible; daily-news-digest/1.0)"}


def get_topics(slugs: list[str] | None = None) -> list[Topic]:
    """Returns the topics for the given slugs (all topics if none), in TOPICS order."""
    if not slugs:
        return list(TOPICS)
    known = {t.slug: t for t in TOPICS}
    unknown = [s for s in slugs if s not in known]
    if unknown:
        raise SystemExit(f"Unknown topic(s): {', '.join(unknown)}. Available: {', '.join(known)}")
    return [t for t in TOPICS if t.slug in slugs]
