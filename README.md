<div align="center">

# 📰 Daily News Digest Agent

**An autonomous AI research agent that reads the news every morning, decides what matters, checks its sources, and briefs you by email or Slack.**

India news · Economy · Tech · Sports · Education & jobs out of the box, plus AI, crypto, markets and MPSC presets, or any topic each user configures in YAML

[![Tests](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/tests.yml/badge.svg)](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/tests.yml)
[![Daily digest](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/daily-digest.yml/badge.svg)](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/daily-digest.yml)
![Python](https://img.shields.io/badge/python-3.15-3776AB?logo=python&logoColor=white)
![Gemini](https://img.shields.io/badge/LLM-Gemini-8E75B2?logo=googlegemini&logoColor=white)
![Delivery](https://img.shields.io/badge/delivers_to-Email_·_Slack-EA4335?logo=gmail&logoColor=white)
![Agent](https://img.shields.io/badge/agent-tool--calling-FF6F00)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

</div>

---

Every day the agent scans hundreds of articles from trusted outlets, Google News (English
and Marathi editions) and Hacker News, and filters out noise and repeats. Then **Gemini
works as a research agent**: it decides which stories matter, **reads articles and searches
for better sources using tools**, and publishes the top 5 per topic. Every bullet must
**cite a real article**, or the agent is told to fix it. The digest lands in each user's
inbox or Slack. No human in the loop.

### 📊 One real run (26 Dec 2026, the five built-in presets)

| Topics | Articles screened | Agent tool calls | Stories published | Fallbacks |
|:---:|:---:|:---:|:---:|:---:|
| 5 | 255 | 15 (11 searches, 4 reads) | 18 | 0 |

## 🤖 Why it's an agent, not just a prompt

| Agent trait | How this project does it |
|---|---|
| **Goal-driven** | Each topic has a *focus* written as an editor's brief, e.g. "results and cut-offs; skip coaching ads" |
| **Uses tools** | Gemini calls `search_news`, `read_article` and `publish_digest`, and chooses which to use and when |
| **Plans within a budget** | It gets at most 3 searches, 6 reads and 8 steps, and decides where to spend them |
| **Self-corrects** | An invalid submission comes back as an error, and the agent fixes it and republishes |
| **Has memory** | A 7-day history per topic means it never repeats a story |
| **Acts autonomously** | Runs on a schedule, delivers by email or Slack, alerts on failure. No human in the loop |

## ✨ What you get

> 📰 **Daily Digest: AI agents and open-source LLMs** · Sat 26 Dec 2026
>
> • **GLM 5.4 Open Weights Released** — A new open-weight model gives developers another
> high-quality option for self-hosted LLM applications. [App Developer Magazine](#)
>
> • **Rogue Tool Edits Open-Weight Models** — An open-source tool lets developers modify
> refusal behaviour in open-weight LLMs by rotating MLP neurons. [Hacker News](#)
>
> • **Tencent Releases Hy4.1 Flash** — Tencent's office-focused open-weight model claims
> near-DeepSeek performance at a much lower cost. [Crypto Briefing](#)

*Stories from the 26 Dec 2026 run. Each source name links to the article; a story backed by
several outlets lists them all (e.g. `Mint · The Hindu`). Slack link previews are off, so the
digest stays compact. By email it arrives as the same list in a formatted HTML message.*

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
        E[Deliver<br/>email · Slack]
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
| **Reason** | Gemini, as a tool-calling agent, gets numbered articles plus a topic-specific *focus*, reads and searches to check stories, and picks the ones that matter, citing each by id | `agent.py` |
| **Verify** | Bullets that cite nothing, or cite an article that doesn't exist, are dropped; if nothing valid remains the run fails instead of posting | `summarize.py` |
| **Act** | Citations become clickable source links; each topic goes to the email addresses and Slack channels its config names | `delivery.py`, `slack.py` |
| **Remember** | Cited stories are saved so tomorrow's digest only has new news | `history.py` |

## 🔁 The research loop (tool calling)

Instead of a single prompt, Gemini runs an agent loop with three tools and a budget:

| Tool | What the agent uses it for |
|---|---|
| `search_news(query)` | Find a trusted outlet's coverage of a story, or a major story missing from the list. Results get new citable ids. |
| `read_article(id)` | Read the article text to check details before summarising, rather than guessing from a headline |
| `publish_digest(bullets)` | Submit the final stories with citations. Invalid citations are **sent back as errors** so the agent corrects itself. |

```mermaid
sequenceDiagram
    participant P as Pipeline
    participant G as Gemini agent
    participant T as Tools
    participant S as Email / Slack
    P->>G: 60 ranked articles + topic focus
    loop up to 8 steps (3 searches, 6 reads)
        G->>T: read_article(#4)
        T-->>G: article text
        G->>T: search_news("GLM 5.4 Reuters")
        T-->>G: new articles #61–#63
    end
    G->>T: publish_digest(bullets)
    alt a citation is invalid
        T-->>G: error: bullet 2 has no valid article ids
        G->>T: publish_digest(fixed bullets)
    end
    T->>S: post digest with source links
```

The final step forces a `publish_digest` call, so the loop always ends. If the agent fails
(errors, quota, no valid output), the topic falls back to a single summarisation call.
Each tool call is logged. From a real scheduled run (26 Dec 2026):

```text
[ai] 🤖 agent started with 60 articles
[ai] 📖 read_article(#9 Hacker News: 'Show HN: Rogue – Edit open-weight language models ') → 2500 chars
[ai] 📖 read_article(#4 Hacker News: 'Bash is the only tool a coding agent needs') → 2500 chars
[ai] 🔎 search_news('Ant InclusionAI Ling 3.3 flash open source') → 4 new articles
[ai] 🔎 search_news('Tencent Hy4.1 Flash open weight') → 10 new articles
[ai] 📤 publish_digest → 4 stories
[ai] ✅ done in 3 steps (2 searches, 2 reads)

[india] 🤖 agent started with 60 articles
[india] 📖 read_article(#40 Hindu BusinessLine: 'Vertis Infrastructure Trust files draft papers wit') → 2500 chars
[india] 🔎 search_news('RBI digital payment rules UPI IMPS refund January 2027') → 9 new articles
[india] 🔎 search_news('SEBI eases additional disclosure norms for Foreign Portfolio Investors') → 2 new articles
[india] 📤 publish_digest → 4 stories
[india] ✅ done in 4 steps (3 searches, 1 reads)

[global] 🤖 agent started with 60 articles
[global] ⚠️ publish_digest rejected: Bullet 1 ('Revolut and Monzo Account for Quarter of') has no valid article ids or headline. …
[global] 📤 publish_digest → 3 stories
[global] ✅ done in 2 steps (0 searches, 0 reads)
```

The `global` run shows self-correction: the first submission cited invalid ids, the error
went back to the agent, and it republished with valid citations.

Run `python digest_agent.py --pipeline` to skip the
agent loop and use one call per topic (fewer Gemini requests).

## 🛡️ Built to be trusted

- **Grounded, not generated.** The model only summarises articles the agent fetched. It never browses on its own, and it is told not to invent specifics for title-only articles.
- **Citation guardrail.** Every bullet must point at a real fetched article. The agent gets one chance to fix bad citations; after that, invalid bullets are removed.
- **Bounded autonomy.** Search, read and step budgets cap cost and runtime; the last step forces publishing.
- **No repeats.** A rolling 7-day memory per topic means each digest is genuinely new.
- **Self-healing.** Gemini calls retry with backoff and fall back to another model on quota or retirement errors; Slack posts retry on rate limits and outages; failing feeds are skipped.
- **Fails loudly.** If a topic can't be produced, a ⚠️ alert goes to that topic's destinations and the scheduled job is marked failed. Other topics still run.
- **Tolerant of model slips.** If the model writes Markdown `**bold**`, numbered lines or grouped citations like `[#3, #7]`, the output is repaired rather than losing the story.
- **Tested.** 142 offline tests, including a scripted fake Gemini client that exercises the agent loop. They cover tool calls, self-correction, budgets, model fallback, user configs and their error messages, email and Slack delivery, parsing, ranking, history and retries, and they run on every push.

## 🗂️ Topics

**Out of the box** ([`configs/default.yaml`](configs/default.yaml)), five generic India-focused digests, each
built from outlet RSS feeds plus Google News India:

| Slug | Digest | Outlet feeds | Focus |
|---|---|---|---|
| `india-news` | India news | The Hindu, Indian Express, NDTV, Hindustan Times | Government, Parliament and courts, states, security, disasters |
| `economy` | Indian economy & business | Economic Times, Mint, Business Standard, Hindu BusinessLine | GDP and inflation, RBI and budget, trade, results, startup funding |
| `tech` | Technology | ET Tech, Mint, Inc42, MediaNama, YourStory | AI, telecom, UPI and fintech, startups, tech policy |
| `sports` | Sports | ESPNcricinfo, Indian Express, The Hindu | Cricket first, plus football, hockey, badminton, chess, athletics |
| `education` | Education & jobs | Indian Express, Times of India | UPSC/SSC/PSC notices, NEET/JEE and boards, results, recruitment |

**Built-in presets**, specialised topics anyone can reuse with `preset: <slug>` (the owner's
private config runs all five):

| Slug | Digest | Sources | Focus |
|---|---|---|---|
| `ai` | AI agents and open-source LLMs | TechCrunch, The Verge, Ars Technica, Wired, MIT Tech Review, Hugging Face, Hacker News | Model and agent releases, open weights, research, funding |
| `crypto` | Crypto | CoinDesk, Cointelegraph, Decrypt, The Block, Bitcoin Magazine | Big moves and their causes, regulation, ETFs, hacks, upgrades |
| `india` | Indian markets | Economic Times, Mint, Business Standard, Hindu BusinessLine, Moneycontrol | Sensex/Nifty, RBI and SEBI, rupee, FII flows, results, IPOs |
| `global` | Global finance | MarketWatch, WSJ, Financial Times, CNBC | Central banks, indices, bonds, FX, oil, macro data |
| `mpsc` | MPSC exams | Google News Marathi (Loksatta, Lokmat, Pudhari, Saamana, NDTV Marathi…) | Recruitment notices, exam dates, admit cards, results, cut-offs; digest in English |

Every topic also searches Google News. Use the presets as they are, tweak them, or create your own.

## 🧑‍💻 Your own topics, per user

Each user writes one YAML file: committed in `configs/`, or kept private in a GitHub secret
(see below). No Python needed: a topic only needs a `name` and some search words. The agent
researches each user's topics and delivers them wherever that user wants: email, Slack, or both.

```yaml
# configs/<your-name>.yaml  (a shortened copy of configs/examples/pradip.yaml)
name: Pradip's digests
deliver:                               # names of secrets, never raw addresses
  - email: PRADIP_EMAIL

topics:
  - preset: mpsc                         # a built-in topic, as is
  - preset: india                        # a built-in topic, tweaked
    language: Hindi
  - name: Pune city news                 # your own topic: name + queries is enough
    queries: [Pune news, PMC Pune]
    region: IN
  - name: Cricket
    queries: [India cricket, IPL, BCCI]
    region: IN
    focus: Match results, squads, injuries and fixtures. Skip fantasy tips and betting.
    preferred_sources: [ESPNcricinfo, Cricbuzz]
    outlet_feeds:
      ESPNcricinfo: https://www.espncricinfo.com/rss/content/story/feeds/0.xml
```

| Key | Required | What it does |
|---|---|---|
| `name` | yes (unless `preset`) | Topic name, shown in Slack |
| `queries` | yes (or `outlet_feeds`) | Google News search words |
| `preset` | | Start from a built-in topic: `ai`, `crypto`, `india`, `global`, `mpsc` |
| `region` | | Google News edition: `US` (default), `IN`, `GB`, `IN-MR` (Marathi) |
| `focus` | | What counts as important, written like a brief to an editor |
| `language` | | Write this digest in another language, e.g. `Hindi`, `Marathi` |
| `preferred_sources` | | Outlets to rank first |
| `outlet_feeds` | | `Outlet: RSS URL` pairs, for direct links and summaries |
| `deliver` | | Where to send it: a list of `email:` / `slack:` secret names. At file level for all topics, or per topic to override |
| `slug` | | Short id for the command line and history; made from the name if left out |

Check a config before committing it:

```bash
python digest_agent.py --check -c configs/<your-name>.yaml    # validate; no network
python digest_agent.py --dry-run -c configs/<your-name>.yaml  # see what news each topic finds
```

Mistakes get specific messages, e.g. `configs/me.yaml: topic 3 (Cricket): unknown key
'querys'. Did you mean 'queries'?`. A broken file never stops other users' digests.
The fully commented example is in [`configs/examples/pradip.yaml`](configs/examples/pradip.yaml).

**Add a user on GitHub:** commit `configs/<name>.yaml`, then add the secrets its `deliver`
list names. The workflow reads every config and secret automatically.

**Keep a config private:** the repo is public, so instead of committing the file, store the
whole YAML in a repo secret named `DIGEST_CONFIG_<NAME>`. It runs exactly like
`configs/<name>.yaml` (same history, same checks; errors name the secret). Keep your copy in
`configs/local/`, which git ignores:

```bash
python digest_agent.py --check -c configs/local/me.yaml   # test it locally
gh secret set DIGEST_CONFIG_ME < configs/local/me.yaml     # store it on GitHub; re-run after edits
```

## 📬 Delivery: email or Slack

| Channel | Best for | Secret the config names holds | One-time sender setup (repo secrets) |
|---|---|---|---|
| ✉️ **Email** | Everyone | One or more addresses, comma-separated | `SMTP_USER`, `SMTP_PASSWORD`; optional `SMTP_HOST`, `SMTP_PORT`, `EMAIL_FROM` |
| 💬 **Slack** | Teams | An incoming-webhook URL | None |

- **Email** goes out as a formatted HTML email with a plain-text copy. Recipients are in Bcc,
  so they never see each other's addresses. With Gmail, turn on 2-step verification and
  create an [app password](https://myaccount.google.com/apppasswords) for `SMTP_PASSWORD`
  (defaults: `smtp.gmail.com`, port 465). Any SMTP provider works, e.g. Brevo
  (`smtp-relay.brevo.com`, port 587).
- **Privacy:** configs only *name* secrets. A raw email address or webhook URL in a config
  is rejected, because the repo is public.
- **Check it works:** `python digest_agent.py --send-test -c configs/<name>.yaml` sends a
  test message to every destination and reports any missing secret.
- If one destination fails, the others still get the digest, and the failure is reported.

WhatsApp isn't supported: the official API needs a Meta Business account, pre-approved
message templates and per-message fees, and unofficial tools break WhatsApp's terms.

## 🚀 Quickstart

```bash
git clone https://github.com/PradipDKshirsagar/daily-news-digest.git && cd daily-news-digest
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

export GEMINI_API_KEY=...            # get one at https://aistudio.google.com/apikey
python3 digest_agent.py                    # every config in configs/, printed locally
python3 digest_agent.py tech sports        # only these topics
python3 digest_agent.py -c configs/me.yaml # only your config
python3 digest_agent.py --pipeline         # one Gemini call per topic, no research loop
python3 digest_agent.py --list-presets     # the built-in topics

export SLACK_WEBHOOK_URL=...               # deliver instead of printing
export PRADIP_EMAIL=... SMTP_USER=... SMTP_PASSWORD=...   # any secret a config names
python3 digest_agent.py --send-test        # test every destination
```

## ⏰ Run it every day (GitHub Actions)

The included workflow runs all topics daily at 03:00 UTC, with no server needed.

1. Add repo secrets under **Settings → Secrets and variables → Actions**:
   `GEMINI_API_KEY`, the sender settings for the channels you use (see Delivery), every
   secret the configs name, and any private `DIGEST_CONFIG_<NAME>` configs.
2. Push. Trigger a first run from **Actions → Daily news digest → Run workflow**.
3. Change the time with the `cron` line in `.github/workflows/daily-digest.yml`.

Posted-story memory persists between runs in the Actions cache. Every config runs each day,
so the number of digests (and Gemini requests) grows with the topics configured.

## 🧰 Tech stack

| Layer | Tools |
|---|---|
| LLM and agent | Google Gemini (`google-genai`), manual function calling, model fallback |
| Data sources | RSS/Atom via `feedparser`, Google News RSS (multi-region, multilingual), Hacker News Firebase API |
| Delivery | SMTP email (`smtplib`, HTML + text), Slack Incoming Webhooks |
| Scheduling and CI | GitHub Actions (cron, Actions cache for memory), pytest on every push |
| Runtime | Python 3.15, `requests`, `truststore` |

## 🏗️ Project structure

```
digest_agent.py            entry point:  python digest_agent.py --help
configs/
├── default.yaml           generic India digests: news, economy, tech, sports, education
├── local/                 your private configs (git-ignored; store them as DIGEST_CONFIG_<NAME> secrets)
└── examples/pradip.yaml   a commented per-user example (never run)
news_digest/
├── config.py              built-in topics (presets), models, limits
├── user_config.py         load and validate per-user YAML configs (files and secrets)
├── sources.py             perceive + filter: feeds, Google News, Hacker News, ranking
├── agent.py               reason: tool-calling research loop (search, read, publish)
├── summarize.py           verify + pipeline fallback: prompt, citation checks, rendering
├── delivery.py            act: email and Slack delivery, test messages
├── slack.py               Slack webhook posting with retries
├── history.py             remember: 7-day posted-story memory
├── models.py              Article and Destination dataclasses
└── main.py                orchestration, per-topic isolation, failure alerts
tests/                     offline tests, no network or API key:  python -m pytest
```

## 📚 More

- [ARCHITECTURE.md](ARCHITECTURE.md): design goals, run lifecycle, agent loop internals, failure handling
- [CONTRIBUTING.md](CONTRIBUTING.md): dev setup and a step-by-step guide to adding a topic
- [LICENSE](LICENSE): MIT

## 🛣️ Roadmap

- [x] Tool-calling research agent: Gemini decides what to search and read before publishing
- [ ] Slack Block Kit layout with header, dividers and article counts
- [ ] Weekly "top stories" roll-up per topic
- [x] Email delivery
- [x] Per-user configs, public in `configs/` or private in `DIGEST_CONFIG_<NAME>` secrets
- [ ] WhatsApp via the official Business API (templates and per-message fees)
- [x] Digest language per topic (`language: Hindi`, `language: Marathi`)
- [ ] Per-topic schedules (e.g. Indian markets before market open)
