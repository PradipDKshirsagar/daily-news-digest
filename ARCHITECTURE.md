# Architecture

This document explains how the Daily News Digest Agent is put together and why. For setup,
see the [README](README.md).

## Design goals

1. **Grounded output.** The model only writes about articles the agent fetched, and every
   bullet must cite one. A digest that can't be traced to sources is worse than none.
2. **Bounded autonomy.** The LLM decides *what* to research, but code decides *how much*:
   fixed budgets for searches, reads and steps keep cost and runtime predictable.
3. **Degrade, don't die.** A failing feed, model or topic must not take down the run.
4. **Configuration over code.** Each user's topics are a YAML file in `configs/`, or a
   `DIGEST_CONFIG_<NAME>` secret for configs that shouldn't be public; built-in topics are
   reusable presets. Config mistakes get precise messages and never stop other users.
5. **Testable without the network.** Every external call can be replaced in tests.

## Run lifecycle

```mermaid
flowchart TD
    Start([python digest_agent.py]) --> Configs[Load configs/*.yaml and<br/>DIGEST_CONFIG_* secrets<br/>validate, resolve presets]
    Configs --> Topics{for each user's topic}
    Topics --> Load[Load 7-day history<br/>history/slug.json]
    Load --> Fetch[Fetch candidates<br/>outlet feeds · Google News · HN]
    Fetch --> Select[Select: dedupe, drop seen and blocked,<br/>rank preferred first, cap per outlet, top 60]
    Select --> Desc[Fetch page descriptions<br/>for direct links]
    Desc --> Mode{mode}
    Mode -- agent --> Agent[Tool-calling loop<br/>agent.py]
    Mode -- pipeline --> Pipe[One summarisation call<br/>summarize.py]
    Agent -- fails --> Pipe
    Agent --> Validate[Validate citations]
    Pipe --> Validate
    Validate --> Render[Render per channel<br/>Slack links · email HTML]
    Render --> Post[Deliver: email · Slack<br/>to each destination the config names]
    Post --> Save[Save cited stories to history]
    Save --> Topics
    Topics -- any topic raised --> Alert[⚠️ alert to its destinations,<br/>continue, exit 1 at the end]
```

## Modules

| Module | Responsibility | Key decisions |
|---|---|---|
| `config.py` | Built-in topics (presets) and limits as plain data (`Topic` dataclass) | A test validates every built-in topic |
| `user_config.py` | Per-user YAML configs → `Profile` (topics + destination secret names) | `yaml.safe_load`; unknown keys get "did you mean" hints; raw webhook URLs and email addresses are refused so they stay out of the public repo; secrets resolve from env or `DIGEST_SECRETS` (`toJSON(secrets)` in Actions), so adding a user needs no workflow edit. A `DIGEST_CONFIG_<NAME>` secret holds a whole config and gets the same key as `configs/<name>.yaml` (a file with that name wins) |
| `sources.py` | Perceive and filter | Outlet feeds are fetched before Google News, so when both carry a headline the direct link and summary win |
| `agent.py` | Tool-calling research loop | Manual function calling (automatic calling disabled) so the code controls budgets, validation and termination |
| `summarize.py` | Prompt, single-call pipeline, citation validation, link rendering | The model cites `[#id]` and never writes URLs, so links can't be garbled or invented. Common slips (`**bold**`, numbered lines, `[#3, #7]`) are repaired; a run of citations renders as `Source · Source`, one link per outlet |
| `history.py` | 7-day memory keyed by link and lowercase title, per user and topic (`history/<user>/<topic>.json`; the default config keeps `history/<topic>.json`) | A title key catches the same story syndicated under different URLs |
| `delivery.py` | Email (SMTP, HTML + text, recipients in Bcc) and Slack | One digest format, rendered per channel from parsed bullets |
| `slack.py` | Webhook posting | Link previews off; retries 429/5xx/network errors; 4xx fails fast with Slack's error text |
| `main.py` | Orchestration | Each topic runs in isolation; history is saved only after a successful post |
| `metrics.py` | Per-topic metrics: articles, searches, reads, publish attempts, stories, fallback, model calls, tokens, time | The Gemini call sites report usage to the current topic; the Actions job summary collapses private configs into one row; only public topics are saved for the site |
| `site.py` | Public archive (GitHub Pages) | Only `public: true` configs; digests saved as structured JSON (headline, summary, sources) and rendered to static HTML with everything escaped and only http(s) links |
| `evals/harness.py` | Agent vs pipeline evaluation | Same snapshot for both modes; a record/replay cassette freezes the web; the judge gets identical evidence for both modes; deterministic metrics are computed in code |

## The agent loop

The agent is given the ranked article list as its first user turn and a system instruction
with the topic's `focus`. Each step is one `generate_content` call:

```
contents = [articles]
for step in 1..AGENT_MAX_STEPS:
    response = gemini(contents, tools, force_publish = step == last)
    contents += response.content            # kept as-is to preserve thought signatures
    if no tool calls: nudge "call publish_digest"; continue
    results = [dispatch(call) for call in response.function_calls]
    if published: return
    contents += results
raise "did not publish"                     # main.py falls back to the pipeline
```

| Tool | Guardrails |
|---|---|
| `search_news(query)` | Max `AGENT_MAX_SEARCHES`. Results are deduped against the pool, already-posted stories and blocked sources, and get the next ids |
| `read_article(id)` | Max `AGENT_MAX_READS`. Google News redirect links are refused with a hint to search for the outlet's own article. Returns paragraph text only, capped at 2,500 characters |
| `publish_digest(bullets)` | Bullets need a headline and at least one valid id. The first invalid attempt is returned as an error so the model can fix it; on the second, invalid bullets are dropped |

**Why a fallback rather than a retry?** Agent failures are usually quota or model
behaviour, and retrying the whole loop multiplies cost. The single-call pipeline needs one
request and still enforces citations.

**Why preserve the model turn verbatim?** Gemini 3 models attach thought signatures to
function-call turns. Rebuilding the turn from parsed calls drops them and can degrade or
reject follow-up calls.

## Failure handling

| Failure | Behaviour |
|---|---|
| A feed is down, rate-limited or blocked | Logged and skipped |
| Hacker News API down | Topic continues without HN |
| Gemini 5xx / transient errors | SDK retries with exponential backoff (4 attempts) |
| Gemini 404 (retired) or 429 (quota) | Next model in `MODELS` |
| Agent errors or never publishes | Pipeline fallback for that topic |
| Model output has no valid citations | Topic fails (nothing unverified is posted) |
| Slack 429 / 5xx / network | 3 attempts with backoff |
| One destination fails, others succeed | The others still get the digest; history is saved; the failure is reported and alerted |
| Invalid config file or `DIGEST_CONFIG_*` secret | Reported with file (or secret name), topic and fix; other users' configs still run; exit code 1 |
| Config names a secret that isn't set | Warning; the digest is printed instead of posted |
| Any unhandled error in a topic | ⚠️ alert to that topic's destinations; other topics still run; exit code 1 |

## Evaluation

`python -m evals snapshot` saves each default topic's candidate articles. `python -m evals run`
then writes each digest in both modes and judges every story:

```
for topic in snapshots:
    for mode in (agent, pipeline):
        digest = write(topic, mode)          # requests.get → cassette (record once, replay after)
        fetch every cited page via cassette  # identical evidence for both modes
        scores = judge(topic.focus, digest, evidence)   # JSON schema: relevance, grounded, duplicates
aggregate per mode → evals/results/<date>.{json,md}
```

The agent reads pages as part of its work, while the pipeline never does. If the judge only
saw what each mode had read, the agent would look more grounded simply because it had more
text. So the judge's evidence is fetched for every cited article in both modes. Cassettes and
snapshots stay out of git (`evals/data/` is ignored) because they contain article excerpts.

## Design decisions and lessons

**Manual function calling, not the SDK's automatic loop.** The loop in `agent.py` owns every
step, so it can enforce search, read and step budgets, force `publish_digest` on the last step,
and record metrics per call. The model's turn is appended verbatim, because Gemini's thought
signatures must come back unchanged or later turns lose their reasoning context.

**The model cites ids; code renders links.** The model never writes a URL or an outlet name.
It cites `[#id]` from the article list, and code turns ids into links. A hallucinated source
can't reach a reader: an unknown id is rejected, the agent gets one chance to fix it, and any
bullet still invalid is dropped.

**Fall back instead of retrying the same thing.** A 404 (retired model) or 429 (quota) won't
fix itself on a retry, so the caller moves to the next model. If the agent errors or never
publishes, that topic falls back to the single-call pipeline. A worse digest beats no digest,
and the fallback is recorded in the run metrics so it is visible.

**Evaluate before claiming.** The first evaluation run showed only 40% of the agent's first
`publish_digest` calls had valid citations. The article list shows `[#12]`, and the agent only
accepted plain integers, so `"#12"` and `"12"` were thrown away. Accepting those forms (and
logging what the model sent on a rejection) raised it to 80%. The same harness also kept a
claim out of the README: grounding favoured the agent in run 1 (100% vs 96%) and the pipeline
in run 2 (87% vs 96%), so it is reported as unsettled. The judge sees identical evidence for
both modes; otherwise the agent would look more grounded just because it read more pages.

**Record and replay the web.** News changes by the minute, so a comparison is only fair if
both modes, and a re-run, see the same pages. Every `requests.get` in the evaluation goes
through a cassette, and HTML is stored as extracted text only.

**Test feeds from where they run.** Feeds that worked on a laptop failed on GitHub's runners:
Indian Express and News18 returned 403, and VentureBeat and CoinDesk returned 429. Candidates
were checked from a runner before any swap, and blocked outlets are still covered through
Google News.

**Private by default.** The repo and its Actions run pages are public, so configs only name
secrets, never contain them. Private configs live in `DIGEST_CONFIG_<NAME>` secrets, are never
archived, and are combined into one row in job summaries. One surprise: GitHub masks *every
line* of a secret in logs, so a config line that was just `#` masked every `#` in the output.
Secrets that hold multi-line YAML must not contain short, common lines.

## Network notes

`truststore` makes Python verify TLS with the operating system's trust store. This is
needed behind corporate TLS-inspecting proxies, whose CA certificates fail the strict
checks in Python 3.13+. On GitHub Actions it has no effect beyond using the system
store.

## Testing strategy

- `tests/conftest.py` blocks all real HTTP calls; any test that tries one fails.
- A `ScriptedClient` fake replays Gemini turns (tool calls, text or exceptions), so the
  agent loop is tested end to end: self-correction, budgets, forced publishing and
  model fallback.
- Time, sleeps and history paths are injectable or monkeypatched, so tests are
  deterministic and run in under a second.
