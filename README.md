<div align="center">

# 📰 Daily News Digest Agent

**An autonomous AI research agent that reads the news every morning, decides what matters, checks its sources, and briefs you by email or Slack.**

India news · Economy & business · Technology · Sports · Education & jobs, or any topic each user configures in YAML

[![Tests](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/tests.yml/badge.svg)](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/tests.yml)
[![Coverage](https://img.shields.io/endpoint?url=https://pradipdkshirsagar.github.io/daily-news-digest/badges/coverage.json)](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/tests.yml)
[![Ruff](https://img.shields.io/badge/lint-ruff-D7FF64?logo=ruff&logoColor=black)](https://docs.astral.sh/ruff/)
[![mypy](https://img.shields.io/badge/types-mypy-2A6DB2)](https://mypy-lang.org/)
[![Daily digest](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/daily-digest.yml/badge.svg)](https://github.com/PradipDKshirsagar/daily-news-digest/actions/workflows/daily-digest.yml)
![Python](https://img.shields.io/badge/python-3.15-3776AB?logo=python&logoColor=white)
![Gemini](https://img.shields.io/badge/LLM-Gemini-8E75B2?logo=googlegemini&logoColor=white)
![Delivery](https://img.shields.io/badge/delivers_to-Email_·_Slack-EA4335?logo=gmail&logoColor=white)
![Agent](https://img.shields.io/badge/agent-tool--calling-FF6F00)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**[🌐 Read today's digests](https://pradipdkshirsagar.github.io/daily-news-digest/)** · [📈 Evaluation](#-evaluation-agent-vs-single-call-pipeline) · [🧠 How it works](#-how-the-agent-works)

</div>

---

Every day the agent scans hundreds of articles from trusted Indian outlets and Google News
India, and filters out noise and repeats. Then **Gemini
works as a research agent**: it decides which stories matter, **reads articles and searches
for better sources using tools**, and publishes the top 5 per topic. Every bullet must
**cite a real article**, or the agent is told to fix it. The digest lands in each user's
inbox or Slack. No human in the loop.

### 🎯 Results at a glance

- **Live:** runs every morning on GitHub Actions and publishes to a [public archive site](https://pradipdkshirsagar.github.io/daily-news-digest/), with per-run metrics (tool calls, tokens, time).
- **Measured, not assumed:** an [evaluation harness](#-evaluation-agent-vs-single-call-pipeline) compares the agent with a single-call pipeline on identical, replayed inputs, scored by an LLM judge. It runs weekly, and the site shows the trend.
- **The evaluation found a real bug:** valid citations on the agent's first try went from **40% to 80%** after fixing how it parsed article ids. It also showed what's *not* settled yet: grounding flipped between runs, so no claim is made there.
- **Designed for failure:** model fallback on quota or retirement errors, pipeline fallback if the agent fails, bounded search/read/step budgets, citation guardrails, per-topic isolation and loud alerts.
- **Engineering:** 177 offline tests (96% coverage), ruff and mypy in CI, a Docker image, `pyproject.toml` packaging and a [CHANGELOG](CHANGELOG.md). Design trade-offs and lessons are in [ARCHITECTURE.md](ARCHITECTURE.md#design-decisions-and-lessons).

<p align="center">
  <a href="https://pradipdkshirsagar.github.io/daily-news-digest/"><img src="docs/images/site.png" width="800" alt="The public archive site: today's economy digest, five stories each linked to its source"></a>
  <br><sub>The live archive site, 30 Dec 2026: every bullet links to the article the agent cited.</sub>
</p>

<p align="center">
  <img src="docs/images/slack.png" width="800" alt="Three digests delivered to Slack: India news, economy and technology, each story with its source links">
  <br><sub>The same morning in Slack: one message per topic, sources joined with · and link previews turned off.</sub>
</p>

### 📊 One real run (29 Dec 2026, the five topics in `configs/default.yaml`)

| Topics | Articles screened | Agent tool calls | Stories published | Fallbacks |
|:---:|:---:|:---:|:---:|:---:|
| 5 | 300 | 14 (4 searches, 10 reads) | 24 | 0 |

## 🤖 Why it's an agent, not just a prompt

| Agent trait | How this project does it |
|---|---|
| **Goal-driven** | Each topic has a *focus* written as an editor's brief, e.g. "UPSC, NEET and board exam results; skip coaching ads" |
| **Uses tools** | Gemini calls `search_news`, `read_article` and `publish_digest`, and chooses which to use and when |
| **Plans within a budget** | It gets at most 3 searches, 6 reads and 8 steps, and decides where to spend them |
| **Self-corrects** | An invalid submission comes back as an error, and the agent fixes it and republishes |
| **Has memory** | A 7-day history per topic means it never repeats a story |
| **Acts autonomously** | Runs on a schedule, delivers by email or Slack, alerts on failure. No human in the loop |

## ✨ What you get

> 📰 **Daily Digest: Indian economy & business** · Tue 29 Dec 2026
>
> • **India's FY27 GDP growth seen at 7.3%** — Industrial growth is expected to stay weak in
> the coming months. [Hindu BusinessLine](#)
>
> • **Complaints to RBI Ombudsman up 24%** — Credit cards and loans drove most of the rise
> in complaints. [Economic Times](#)
>
> • **Credit card spends slip 10% in November** — Spending fell to ₹2.19 trillion from the
> previous month. [Business Standard](#)

*Format example built from real 29 Dec 2026 headlines; the agent's own wording varies. Each source name links to the article; a story backed by
several outlets lists them all (e.g. `Mint · The Hindu`). Slack link previews are off, so the
digest stays compact. By email it arrives as the same list in a formatted HTML message.*

## 🧠 How the agent works

```mermaid
flowchart LR
    subgraph Perceive
        A1[Outlet RSS feeds]
        A2[Google News<br/>per region]
        A3[Hacker News API<br/>optional]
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
| **Perceive** | Pulls the last 36h from each topic's outlet feeds, Google News (region-aware, e.g. India) and optionally Hacker News, plus page descriptions where available | `sources.py` |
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
        G->>T: search_news("RBI bad loans multi-decade low")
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
Each tool call is logged. From a real scheduled run (29 Dec 2026):

```text
[economy] 🤖 agent started with 60 articles
[economy] 📖 read_article(#45 Economic Times: "RBI's SACHET portal gets 8,936 complaints between ") → 2500 chars
[economy] 🔎 search_news('RBI bad loans multi-decade low sensitive sector exposure') → 2 new articles
[economy] 🔎 search_news('India industrial output growth November 2.8% mint economic times') → 1 new articles
[economy] 🔎 search_news('RBI AI quantum risk cyber framework banks') → 10 new articles
[economy] 📤 publish_digest → 5 stories
[economy] ✅ done in 4 steps (3 searches, 2 reads)

[tech] 🤖 agent started with 60 articles
[tech] 📖 read_article(#1 MediaNama: 'What could India’s AI regulation look like? Answer') → 2500 chars
[tech] 📖 read_article(#2 YourStory: 'FarEye Technologies files IPO papers') → 2500 chars
[tech] 📖 read_article(#12 Inc42: 'L&T Sets Sights On Gigawatt-Scale AI Facility With') → 2500 chars
[tech] 📤 publish_digest → 4 stories
[tech] ✅ done in 6 steps (0 searches, 5 reads)

[sports] 🤖 agent started with 60 articles
[sports] ⚠️ publish_digest rejected: Bullet 1 ('Pranav Venkatesh wins World Rapid Chess ') has no valid article ids or headline. …
[sports] 📤 publish_digest → 5 stories
[sports] ✅ done in 2 steps (0 searches, 0 reads)
```

The `sports` run shows self-correction: the first submission cited invalid ids, the error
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
- **Tested.** 177 offline tests (96% coverage), including a scripted fake Gemini client that exercises the agent loop. They cover tool calls, self-correction, budgets, model fallback, user configs and their error messages, email and Slack delivery, parsing, ranking, history, retries, run metrics, the archive site and the evaluation harness. CI runs them on every push, with ruff, mypy and a Docker build.
- **Measured.** Every run reports articles, tool calls, stories, model calls, tokens and time per topic on the Actions run page, and the public site keeps 30-day totals.

## 📈 Evaluation: agent vs single-call pipeline

Does the research loop actually beat one well-prompted call? `evals/` measures it on the
same inputs:

1. **Snapshot** today's candidate articles for every default topic, so both modes see the same list.
2. **Write** each digest twice: with the research agent, and with the single-call pipeline.
   Every web request (the agent's searches and reads, and the judge's evidence pages) goes
   through a record/replay cassette, so a re-run sees exactly the same web.
3. **Judge** each story with a separate Gemini call, giving both modes the same evidence (each
   cited article's title, description and page text): relevance to the topic's focus (1–5),
   whether every claim is supported (grounded: yes / partial / no), and duplicate stories.
4. **Count** the rest in code: stories citing a trusted outlet, distinct outlets, valid
   citations on the first try, tool calls, tokens and time.

<!-- EVAL-RESULTS -->
Two runs on 30 Dec 2026, 5 default topics each, before and after a fix the first run pointed to
([run 1](evals/results/2026-12-30.md), [run 2](evals/results/2026-12-30-after-fix.md)):

| Metric | Agent, run 1 | Agent, run 2 (after fix) | Single call, run 1 | Single call, run 2 |
|---|--:|--:|--:|--:|
| Valid citations on the first try | 40% | **80%** | 100% | 100% |
| Relevance (judge, 1–5) | **4.35** | **4.26** | 4.28 | 4.08 |
| Fully grounded stories (judge) | 100% | 87% | 96% | 96% |
| Unsupported stories (judge) | 0% | 0% | 0% | 0% |
| Stories citing a trusted outlet | 91% | 100% | 96% | 96% |
| Distinct outlets per digest | 3.8 | 3.2 | 4.4 | 4.0 |
| Tool calls per digest | 1.6 | 2.2 | 0 | 0 |
| Tokens per digest | 10,461 | 11,645 | 3,722 | 3,712 |

**What the evaluation found and fixed.** In run 1, only 40% of the agent's first
`publish_digest` calls had valid citations: in 3 of 5 topics every bullet was rejected. The
article list shows ids as `[#12]`, and the agent only accepted plain integers, so ids sent as
`"#12"` or `"12"` were thrown away. After accepting those forms (and logging what the model
sent on any rejection), run 2 reached 80%. The one remaining rejection was an empty bullet.

**What it didn't settle.** The judge rated the agent's stories more relevant in both runs,
but grounding went one way in run 1 (100% vs 96%) and the other in run 2 (87% vs 96%), so there
is no clear winner on grounding yet. No story was judged unsupported in either mode. The agent
costs about 3× the tokens of one call.

**Caveats:** each run takes its own snapshot, so the two runs saw slightly different news; 48
stories per run is a small sample; and the judge is from the same model family as the writer
(run 2: `gemini-3.5-flash` judged 5 digests and `gemini-3.5-flash-lite` 5, after quota limits).
<!-- /EVAL-RESULTS -->

```bash
python -m evals snapshot   # save today's articles (network, no API key)
python -m evals run        # both modes + judge (needs GEMINI_API_KEY); writes evals/results/<date>.md
```

The **Evaluate agent vs pipeline** workflow runs this every Monday (or on demand from Actions):
the table appears on the run's summary page, and each result is added to the evaluation trend
table on the [archive site](https://pradipdkshirsagar.github.io/daily-news-digest/).
The judge is an LLM from the same model family, so treat its scores as a consistent
comparison between the two modes rather than an absolute measure.

## 🌐 Public archive

Every morning the digests from [`configs/default.yaml`](configs/default.yaml) are published to
**[pradipdkshirsagar.github.io/daily-news-digest](https://pradipdkshirsagar.github.io/daily-news-digest/)**:
today's stories with their source links, an archive of past days, and stats for the last 30
runs. Only configs with `public: true` are published; private configs never are. The workflow
saves each digest as JSON on the `gh-pages` branch and rebuilds the static pages with
`python -m news_digest.site`.

## 🗂️ Topics

Five India-focused digests run out of the box, defined in [`configs/default.yaml`](configs/default.yaml):

| Slug | Digest | Outlet feeds | Focus |
|---|---|---|---|
| `india-news` | India news | The Hindu, Times of India, NDTV, Hindustan Times | Government, Parliament and courts, states, security, disasters |
| `economy` | Indian economy & business | Economic Times, Mint, Business Standard, Hindu BusinessLine | GDP and inflation, RBI and budget, trade, results, startup funding |
| `tech` | Technology | ET Tech, Mint, Inc42, MediaNama, YourStory | AI, telecom, UPI and fintech, startups, tech policy |
| `sports` | Sports | ESPNcricinfo, Sportstar, Times of India, The Hindu | Cricket first, plus football, hockey, badminton, chess, athletics |
| `education` | Education & jobs | Times of India, The Hindu | UPSC/SSC/PSC notices, NEET/JEE and boards, results, recruitment |

Every topic also searches Google News India. Edit `configs/default.yaml` to change them, or add your own (below).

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
  - name: Pune city news                 # name + queries is enough
    queries: [Pune news, PMC Pune]
    region: IN
    language: Marathi                    # optional: write this digest in Marathi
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
| `preset` | | Start from a built-in topic (list them with `--list-presets`) and override any key |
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

GitHub hides every line of a secret in the run log, so avoid very short lines in a private
config (a bare `#`, for example, would hide every `#` in the log).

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
pip install -r requirements-dev.txt && pip install -e .   # or: pip install -e ".[dev]"

export GEMINI_API_KEY=...            # get one at https://aistudio.google.com/apikey
python3 digest_agent.py                    # every config in configs/, printed locally
python3 digest_agent.py tech sports        # only these topics
python3 digest_agent.py -c configs/me.yaml # only your config
python3 digest_agent.py --pipeline         # one Gemini call per topic, no research loop
python3 digest_agent.py --list-presets     # the built-in topics

export SLACK_WEBHOOK_URL=...               # deliver instead of printing
export PRADIP_EMAIL=... SMTP_USER=... SMTP_PASSWORD=...   # any secret a config names
python3 digest_agent.py --send-test        # test every destination
news-digest --check                        # same CLI, installed by pip; validates every config
```

Or with Docker (configs are baked in; mount a volume to keep the 7-day memory):

```bash
docker build -t news-digest .
docker run --rm -e GEMINI_API_KEY -v digest-history:/app/history news-digest tech
```

## ⏰ Run it every day (GitHub Actions)

The included workflow runs all topics daily at 03:00 UTC, with no server needed.

1. Add repo secrets under **Settings → Secrets and variables → Actions**:
   `GEMINI_API_KEY`, the sender settings for the channels you use (see Delivery), every
   secret the configs name, and any private `DIGEST_CONFIG_<NAME>` configs.
2. Push. Trigger a first run from **Actions → Daily digest → Run workflow**.
3. Change the time with the `cron` line in `.github/workflows/daily-digest.yml`.

Posted-story memory persists between runs in the Actions cache. Every config runs each day,
so the number of digests (and Gemini requests) grows with the topics configured.

Each run's summary page shows a table per topic: articles, searches, reads, stories, fallback,
model calls, tokens and time. Topics from private configs are combined into one row, because
run pages of a public repo are public. To publish the archive site, create a `gh-pages`
branch and turn on **Settings → Pages → Deploy from branch → gh-pages**.

## 🧰 Tech stack

| Layer | Tools |
|---|---|
| LLM and agent | Google Gemini (`google-genai`), manual function calling, model fallback |
| Data sources | RSS/Atom via `feedparser`, Google News RSS (multi-region, multilingual), Hacker News Firebase API |
| Delivery | SMTP email (`smtplib`, HTML + text), Slack Incoming Webhooks |
| Scheduling and CI | GitHub Actions (cron, Actions cache for memory, weekly evaluation), pytest + coverage, ruff, mypy, Docker build |
| Runtime | Python 3.15, `requests`, `truststore` |

## 🏗️ Project structure

```
digest_agent.py            entry point:  python digest_agent.py --help
configs/
├── default.yaml           generic India digests (public: true, so they're archived)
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
├── metrics.py             per-topic run metrics: tool calls, tokens, time; job summary
├── site.py                public archive: saves digests as JSON, builds the static site
├── models.py              Article and Destination dataclasses
└── main.py                orchestration, per-topic isolation, failure alerts
evals/                     agent vs pipeline: snapshots, record/replay, LLM judge, scores
tests/                     offline tests, no network or API key:  python -m pytest
pyproject.toml             packaging, the news-digest command, ruff/mypy/pytest/coverage settings
Dockerfile                 container image:  docker run news-digest --help
CHANGELOG.md               release notes
```

## 📚 More

- [ARCHITECTURE.md](ARCHITECTURE.md): design goals, run lifecycle, agent loop internals, failure handling, design decisions and lessons
- [CONTRIBUTING.md](CONTRIBUTING.md): dev setup and a step-by-step guide to adding a topic
- [CHANGELOG.md](CHANGELOG.md): release notes
- [LICENSE](LICENSE): MIT

## 🛣️ Roadmap

- [x] Tool-calling research agent: Gemini decides what to search and read before publishing
- [ ] Slack Block Kit layout with header, dividers and article counts
- [ ] Weekly "top stories" roll-up per topic
- [x] Email delivery
- [x] Evaluation harness: agent vs pipeline with an LLM judge
- [x] Public archive site and per-run metrics
- [x] Per-user configs, public in `configs/` or private in `DIGEST_CONFIG_<NAME>` secrets
- [ ] WhatsApp via the official Business API (templates and per-message fees)
- [x] Digest language per topic (`language: Hindi`, `language: Marathi`)
- [ ] Per-topic schedules (e.g. the economy digest before market open)
