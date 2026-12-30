# Contributing

Thanks for helping improve the Daily News Digest Agent. Read [ARCHITECTURE.md](ARCHITECTURE.md)
first for how the pieces fit together.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt && pip install -e .
python -m pytest            # no network or API key needed
```

Before pushing, run what CI runs (settings live in `pyproject.toml`):

```bash
ruff check . && ruff format --check .   # lint and formatting (ruff format . to fix)
mypy                                    # type checks for news_digest/ and evals/
python -m pytest --cov                  # tests with coverage
news-digest --check                     # validate every config
```

To try a real run locally (prints instead of posting when no webhook is set):

```bash
export GEMINI_API_KEY=...
python digest_agent.py tech              # one topic from configs/default.yaml, agent mode
python digest_agent.py --pipeline tech   # one topic, single-call mode
python digest_agent.py --help          # all options
```

## Adding a topic or a user

Topics live in YAML, one file per user in `configs/` (see the commented
[`configs/examples/pradip.yaml`](configs/examples/pradip.yaml)). No Python changes are needed.

1. **Start the file.** Copy the example to `configs/<your-name>.yaml`. Reuse built-in topics
   with `preset:` (list them with `python digest_agent.py --list-presets`), or write your own
   with just `name` and `queries`.
2. **Find good sources.** Try search words with `--dry-run` and refine them:
   ```bash
   python digest_agent.py --dry-run -c configs/<your-name>.yaml
   ```
   - If results are off-topic, make `queries` more specific and add a `focus` saying what to skip.
   - For regional news, try another `region`. For Maharashtra topics, the Marathi edition
     (`IN-MR`) has far better coverage than English.
   - For direct links and summaries, add an outlet's RSS feed under `outlet_feeds`. Check it
     returns entries first:
     ```bash
     python -c "import feedparser,requests; f=feedparser.parse(requests.get('<url>',timeout=15).content); print(len(f.entries), f.entries[0].title)"
     ```
   - If promotional sites appear, add them to `BLOCKED_SOURCES` in `news_digest/config.py`.
3. **Validate:** `python digest_agent.py --check` (no network). Errors name the file, the topic
   and the problem, and suggest the right key for typos.
4. **Delivery.** Add a `deliver:` list of `email:` or `slack:` entries, each the *name* of a
   secret (never the address itself), and add those secrets on GitHub. Without it, topics
   post to `SLACK_WEBHOOK_URL`. Check with `python digest_agent.py --send-test -c
   configs/<your-name>.yaml`.
5. **Commit** the YAML file, or keep it private: save it in `configs/local/` (git-ignored) and
   store it as a secret with `gh secret set DIGEST_CONFIG_<NAME> < configs/local/<name>.yaml`.
   The next scheduled run picks it up either way.

**Changing the default digests** (India news, economy, tech, sports, education) means editing
`configs/default.yaml`. **Changing a built-in preset** (one that every user can `preset`) is a
code change in `TOPICS` in `news_digest/config.py`. Update the README topics tables for either.

## Code changes

- Keep external calls (HTTP, Gemini, time, sleep) injectable or easy to monkeypatch,
  and add tests. `tests/conftest.py` fails any test that makes a real HTTP request.
- Agent tools must enforce their own budgets and validate inputs; return
  `{"error": ...}` to the model rather than raising, so it can recover.
- Never let the model write URLs or source names: it cites `[#id]` and code renders links.
- Run the checks above before pushing; CI runs the same on every push, plus a Docker build.
- Add a line to `CHANGELOG.md` under *Unreleased* for user-visible changes.

## Measuring a change

For changes to prompts, ranking, tools or budgets, compare before and after with the
evaluation harness (see the README's Evaluation section):

```bash
python -m evals snapshot                  # freeze today's articles
python -m evals run                       # writes evals/results/<date>.md
python -m evals run --replay-only         # re-run on exactly the same recorded web
```

## Pull requests

Keep PRs focused, describe the user-visible effect, and include sample output for changes
to prompts, ranking or sources.
