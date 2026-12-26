"""All tunable settings. Edit this file to change topic, sources or behaviour."""

from pathlib import Path

TOPIC = "AI agents and open-source LLMs"  # Used in the prompt and Slack header

# Google News search queries. Tweak these to match TOPIC.
QUERIES = ["AI agents", "open-source LLM", "open weights model"]

# Outlets' own AI feeds: direct article links plus a summary for the model. Fetched first,
# so when Google News carries the same headline, the outlet's version is kept.
OUTLET_FEEDS = {
    "TechCrunch": "https://techcrunch.com/category/artificial-intelligence/feed/",
    "The Verge": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
    "Ars Technica": "https://arstechnica.com/ai/feed/",
    "VentureBeat": "https://venturebeat.com/category/ai/feed/",
    "MIT Technology Review": "https://www.technologyreview.com/topic/artificial-intelligence/feed",
    "The Register": "https://www.theregister.com/software/ai_ml/headlines.atom",
    "Wired": "https://www.wired.com/feed/tag/ai/latest/rss",
    "Hugging Face": "https://huggingface.co/blog/feed.xml",
}

# Hacker News top stories are kept if the title contains any of these (case-insensitive).
HN_KEYWORDS = ["agent", "llm", "open-source", "open source", "open weight", "open-weight"]
HN_MIN_POINTS = 20
HN_TOP_N = 200  # How many HN top stories to scan

# Outlets to favour. Matched case-insensitively as a substring of the source name.
PREFERRED_SOURCES = [
    "Reuters", "Bloomberg", "Associated Press", "Financial Times", "The Verge",
    "TechCrunch", "Wired", "Ars Technica", "VentureBeat", "MIT Technology Review",
    "The Information", "Axios", "CNBC", "The New York Times", "The Register",
    "ZDNet", "InfoWorld", "Hugging Face", "Hacker News",
]

# Tried in order; the next model is used if one is unavailable or out of quota.
MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]

# 36h rather than 24h so a late or skipped run leaves no gap; history prevents repeats.
LOOKBACK_HOURS = 36
MAX_ARTICLES = 60  # Cap on articles sent to the model

HISTORY_FILE = Path(__file__).resolve().parent.parent / "sent_history.json"
HISTORY_DAYS = 7  # Stories posted within this many days are not repeated

USER_AGENT = {"User-Agent": "Mozilla/5.0 (compatible; daily-news-digest/1.0)"}
