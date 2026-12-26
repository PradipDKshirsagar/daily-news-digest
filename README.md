<div align="center">

# 📰 Daily News Digest Agent

**An autonomous AI agent that reads the news every morning, decides what matters, and briefs you in Slack.**

[![Tests](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/tests.yml/badge.svg)](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/tests.yml)
[![Daily digest](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/daily-digest.yml/badge.svg)](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/daily-digest.yml)
![Python](https://img.shields.io/badge/python-3.15-3776AB?logo=python&logoColor=white)
![Gemini](https://img.shields.io/badge/LLM-Gemini-8E75B2?logo=googlegemini&logoColor=white)
![Slack](https://img.shields.io/badge/output-Slack-4A154B?logo=slack&logoColor=white)

</div>

---

Every day the agent scans hundreds of articles from trusted outlets, Google News and Hacker
News, filters out noise and repeats, asks **Gemini** to pick the 5 most significant stories
per topic, **verifies every claim is cited** to a real article, and posts a clean digest to
Slack. No human in the loop.

## ✨ What you get

> **Daily Digest: AI agents and open-source LLMs**
>
> • **GLM 5.4 Open Weights Released** — A new open-weight model gives developers another
> high-quality option for self-hosted LLM applications. [App Developer Magazine](#)
>
> • **Rogue Tool Edits Open-Weight Models** — An open-source tool lets developers modify
> refusal behaviour in open-weight LLMs by rotating MLP neurons. [Hacker News](#)
>
> • **Tencent Releases Hy4.1 Flash** — Tencent's office-focused open-weight model claims
> near-DeepSeek performance at a much lower cost. [Crypto Briefing](#)

*Example output. In Slack, each source name links to the article.*

## 🧠 How the agent works

```mermaid
flowchart LR
    subgraph Perceive
        A1[Outlet RSS feeds]
        A2[Google News<br/>per region]
        A3[Hacker News API]
    end
    subgraph Filter
        B[Dedupe · drop repeats<br/>block spam · rank<br/>trusted outlets first]
    end
    subgraph Reason
        C[Gemini picks top 5<br/>and explains why<br/>each story matters]
    end
    subgraph Verify
        D[Drop any bullet<br/>without a valid<br/>citation]
    end
    subgraph Act
        E[Post to Slack<br/>per topic channel]
    end
    subgraph Remember
        F[(Posted-story<br/>history · 7 days)]
    end
    A1 & A2 & A3 --> B --> C --> D --> E --> F
    F -. skip already-posted .-> B
```

| Stage | What happens | Code |
|---|---|---|
| **Perceive** | Pulls the last 36h from each topic's outlet feeds, Google News (region-aware, e.g. India) and Hacker News, plus page descriptions where available | `sources.py` |
| **Filter** | Dedupes by title and link, skips stories posted in the last 7 days, blocks promotional sites, caps any one outlet, ranks trusted outlets first | `sources.py`, `history.py` |
| **Reason** | Gemini receives numbered articles plus a topic-specific *focus* and picks the stories that matter, citing each by id | `summarize.py` |
| **Verify** | Bullets that cite nothing, or cite an article that doesn't exist, are dropped; if nothing valid remains the run fails instead of posting | `summarize.py` |
| **Act** | Citations become clickable source links; each topic posts to its own Slack channel | `slack.py` |
| **Remember** | Cited stories are saved so tomorrow's digest only has new news | `history.py` |

## 🛡️ Built to be trusted

- **Grounded, not generated.** The model only summarises articles the agent fetched. It never browses on its own, and it is told not to invent specifics for title-only articles.
- **Citation guardrail.** Every bullet must point at a real fetched article, or it is removed.
- **No repeats.** A rolling 7-day memory per topic means each digest is genuinely new.
- **Self-healing.** Gemini calls retry with backoff and fall back to another model on quota or retirement errors; Slack posts retry on rate limits and outages; failing feeds are skipped.
- **Fails loudly.** If a topic can't be produced, a ⚠️ alert is posted to Slack and the scheduled job is marked failed. Other topics still run.
- **Tested.** 59 offline tests cover parsing, ranking, citation checks, history, retries and the end-to-end flow, and they run on every push.

## 🗂️ Topics

| Slug | Digest | Sources | Focus |
|---|---|---|---|
| `ai` | AI agents and open-source LLMs | TechCrunch, The Verge, Ars Technica, Wired, MIT Tech Review, Hugging Face, Hacker News | Model and agent releases, open weights, research, funding |
| `crypto` | Crypto | CoinDesk, Cointelegraph, Decrypt, The Block, Bitcoin Magazine | Big moves and their causes, regulation, ETFs, hacks, upgrades |
| `india` | Indian markets | Economic Times, Mint, Business Standard, Hindu BusinessLine, Moneycontrol | Sensex/Nifty, RBI and SEBI, rupee, FII flows, results, IPOs |
| `global` | Global finance | MarketWatch, WSJ, Financial Times, CNBC | Central banks, indices, bonds, FX, oil, macro data |

Every topic also searches Google News. Adding a topic is a few lines in `news_digest/config.py`:

```python
Topic(
    slug="climate",
    name="Climate tech",
    focus="Policy, funding rounds, and breakthroughs in clean energy and carbon removal.",
    queries=["climate tech", "carbon capture", "renewable energy"],
    outlet_feeds={"Canary Media": "https://www.canarymedia.com/rss.rss"},
    preferred_sources=["Reuters", "Bloomberg", "Canary Media"],
),
```

## 🚀 Quickstart

```bash
git clone https://github.com/PradipDKshirsagar/daily-news-digest.git && cd daily-news-digest
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

export GEMINI_API_KEY=...            # get one at https://aistudio.google.com/apikey
python3 digest_agent.py              # all topics, printed locally
python3 digest_agent.py crypto india # only these topics

export SLACK_WEBHOOK_URL=...         # post to Slack instead of printing
export SLACK_WEBHOOK_URL_CRYPTO=...  # optional: a separate channel per topic
```

## ⏰ Run it every day (GitHub Actions)

The included workflow runs all topics daily at 03:00 UTC, with no server needed.

1. Add repo secrets under **Settings → Secrets and variables → Actions**:
   `GEMINI_API_KEY`, `SLACK_WEBHOOK_URL`, and optionally `SLACK_WEBHOOK_URL_<SLUG>` per topic.
2. Push. Trigger a first run from **Actions → Daily news digest → Run workflow**.
3. Change the time with the `cron` line in `.github/workflows/daily-digest.yml`.

Posted-story memory persists between runs in the Actions cache.

## 🏗️ Project structure

```
digest_agent.py            entry point:  python digest_agent.py [topic ...]
news_digest/
├── config.py              topics, sources, models, limits
├── sources.py             perceive + filter: feeds, Google News, Hacker News, ranking
├── summarize.py           reason + verify: prompt, Gemini with fallback, citation checks
├── slack.py               act: webhook posting with retries
├── history.py             remember: 7-day posted-story memory
├── models.py              Article dataclass
└── main.py                orchestration, per-topic isolation, failure alerts
tests/                     offline tests, no network or API key:  python -m pytest
```

## 🛣️ Roadmap

- [ ] Tool-calling mode: let Gemini decide which feeds to search and which articles to read in full
- [ ] Slack Block Kit layout with header, dividers and article counts
- [ ] Weekly "top stories" roll-up per topic
- [ ] Email and Telegram delivery
