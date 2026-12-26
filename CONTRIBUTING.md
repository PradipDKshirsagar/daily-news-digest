# Contributing

Thanks for helping improve the Daily News Digest Agent. Read [ARCHITECTURE.md](ARCHITECTURE.md)
first for how the pieces fit together.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest            # no network or API key needed
```

To try a real run locally (prints instead of posting when no webhook is set):

```bash
export GEMINI_API_KEY=...
python digest_agent.py ai              # one topic, agent mode
python digest_agent.py --pipeline ai   # one topic, single-call mode
```

## Adding a topic

Topics are data in `TOPICS` in `news_digest/config.py`; no other code changes are needed.

1. **Find sources.** Check that each outlet RSS feed returns recent entries:
   ```bash
   python -c "import feedparser,requests; f=feedparser.parse(requests.get('<url>',timeout=15).content); print(len(f.entries), f.entries[0].title)"
   ```
   If outlet feeds are mostly off-topic, leave `outlet_feeds={}` and rely on Google News
   queries. For regional news, compare Google News editions (`region`); for Maharashtra
   topics, the Marathi edition (`IN-MR`) has far better coverage than English.
2. **Add the entry.**
   ```python
   Topic(
       slug="upsc",                        # lowercase; used on the CLI and in env var names
       name="UPSC exams",                  # Slack header
       focus="Notifications, exam dates, results ... Skip coaching ads.",
       queries=["UPSC", "UPSC result"],
       outlet_feeds={},
       preferred_sources=["Indian Express", "The Hindu"],
       region="IN",
   ),
   ```
   Write `focus` as instructions to an editor: what counts as significant, what to skip,
   and the output language if it isn't obvious.
3. **Check what gets fetched** without calling Gemini:
   ```bash
   python -c "
   import truststore; truststore.inject_into_ssl()
   from news_digest import config, sources
   for a in sources.collect_articles(config.get_topics(['upsc'])[0], {})[:15]:
       print('★' if a.preferred else ' ', a.source, '|', a.title[:80])"
   ```
   If promotional sites appear, add them to `BLOCKED_SOURCES`.
4. **Optional channel.** Add `SLACK_WEBHOOK_URL_<SLUG>` to the env list in
   `.github/workflows/daily-digest.yml` and as a repo secret.
5. **Update the topics table** in the README.

## Code changes

- Keep external calls (HTTP, Gemini, time, sleep) injectable or easy to monkeypatch,
  and add tests. `tests/conftest.py` fails any test that makes a real HTTP request.
- Agent tools must enforce their own budgets and validate inputs; return
  `{"error": ...}` to the model rather than raising, so it can recover.
- Never let the model write URLs or source names: it cites `[#id]` and code renders links.
- Run `python -m pytest` before pushing; CI runs the same on every push.

## Pull requests

Keep PRs focused, describe the user-visible effect, and include sample output for changes
to prompts, ranking or sources.
