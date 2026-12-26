# daily-news-digest

Fetches the last 36 hours of news on a topic (outlet RSS feeds, Google News, Hacker News),
has Gemini pick and summarise the top 5 stories with citations, and posts them to Slack.

## Run

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export GEMINI_API_KEY=...            # required
export SLACK_WEBHOOK_URL=...         # optional; without it the digest is printed locally
python3 digest_agent.py
```

Settings (topic, queries, feeds, preferred outlets, models) are in `news_digest/config.py`.

## Layout

| Path | Purpose |
|---|---|
| `digest_agent.py` | Entry point |
| `news_digest/sources.py` | Fetch, dedupe and rank articles |
| `news_digest/summarize.py` | Prompt, Gemini call with model fallback, citation checks, link rendering |
| `news_digest/history.py` | `sent_history.json`: stories already posted (not repeated for 7 days) |
| `news_digest/slack.py` | Webhook posting with retries |
| `news_digest/main.py` | Orchestration and failure reporting |
| `tests/` | `python -m pytest` (no network or API key needed) |

## Schedule

`.github/workflows/daily-digest.yml` runs daily at 03:00 UTC. Add repo secrets
`GEMINI_API_KEY` and `SLACK_WEBHOOK_URL`. `tests.yml` runs the tests on every push.
