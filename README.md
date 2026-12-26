# daily-news-digest

Fetches the last 36 hours of news per topic (outlet RSS feeds, Google News, Hacker News),
has Gemini pick and summarise the top 5 stories with citations, and posts one Slack digest
per topic.

## Topics

| Slug | Digest | Sources |
|---|---|---|
| `ai` | AI agents and open-source LLMs | TechCrunch, The Verge, Ars Technica, Wired, MIT Tech Review, Hugging Face, Hacker News, Google News |
| `crypto` | Crypto | CoinDesk, Cointelegraph, Decrypt, The Block, Bitcoin Magazine, Google News |
| `india` | Indian markets | Economic Times, Mint, Business Standard, Hindu BusinessLine, Moneycontrol, Google News India |
| `global` | Global finance | MarketWatch, WSJ, Financial Times, CNBC, Google News |

Add or change topics in `TOPICS` in `news_digest/config.py`: name, focus (what the model
should treat as significant), Google News queries and region, outlet feeds, preferred
outlets, and optional Hacker News keywords.

## Run

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export GEMINI_API_KEY=...            # required
export SLACK_WEBHOOK_URL=...         # optional; without it the digest is printed locally
export SLACK_WEBHOOK_URL_CRYPTO=...  # optional per-topic channel (SLACK_WEBHOOK_URL_<SLUG>)
python3 digest_agent.py              # all topics
python3 digest_agent.py crypto india # only these
```

Other settings (models, lookback window, blocked sources, per-outlet cap) are also in
`news_digest/config.py`. If one topic fails the others still run; the exit code is 1.

## Layout

| Path | Purpose |
|---|---|
| `digest_agent.py` | Entry point |
| `news_digest/sources.py` | Fetch, dedupe and rank articles |
| `news_digest/summarize.py` | Prompt, Gemini call with model fallback, citation checks, link rendering |
| `news_digest/history.py` | `history/<slug>.json`: stories already posted (not repeated for 7 days) |
| `news_digest/slack.py` | Webhook posting with retries |
| `news_digest/main.py` | Orchestration and failure reporting |
| `tests/` | `python -m pytest` (no network or API key needed) |

## Schedule

`.github/workflows/daily-digest.yml` runs all topics daily at 03:00 UTC. Add repo secrets
`GEMINI_API_KEY` and `SLACK_WEBHOOK_URL`, plus optional `SLACK_WEBHOOK_URL_AI`,
`_CRYPTO`, `_INDIA`, `_GLOBAL` to send a topic to its own channel. `tests.yml` runs the tests on every push.
