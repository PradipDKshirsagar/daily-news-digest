# Changelog

All notable changes to this project. Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-30

First tagged release: an autonomous news research agent that runs every morning on GitHub
Actions, delivers cited digests by email, Slack and a public website, and is measured by its
own evaluation harness.

### Agent
- Tool-calling research loop with Gemini: `search_news`, `read_article` and `publish_digest`,
  with manual function calling so code controls budgets, validation and termination.
- Bounded autonomy: at most 3 searches, 6 reads and 8 steps; the last step forces a publish.
- Citation guardrail: every story must cite a fetched article; invalid citations are returned
  to the model as errors so it corrects itself; links are rendered by code, never by the model.
- Article ids are accepted as the model sends them (`12`, `"12"`, `"#12"`, `"[#12]"`), and a
  rejection logs what was sent. Found by the evaluation: first-try valid citations went from
  40% to 80%.
- 7-day memory so stories never repeat; fallback to the next model on quota or retirement
  errors, and to a single summarisation call if the agent fails.

### Evaluation and observability
- `evals/`: the research agent vs a single-call pipeline on the same article snapshot, with a
  record/replay cassette for every web request and an LLM judge given identical evidence for
  both modes (relevance, grounded, duplicates), plus metrics computed in code.
- Weekly scheduled evaluation; results are published to the site as a trend table.
- Per-topic run metrics (articles, searches, reads, stories, fallbacks, model calls, tokens,
  time) on every run's summary page; private configs are collapsed into one row.

### Delivery and configuration
- Generic India-focused default digests: India news, economy & business, technology, sports,
  education & jobs, with outlet feeds checked from GitHub's runners.
- Per-user YAML configs, public in `configs/` or private in `DIGEST_CONFIG_<NAME>` secrets.
- Email (HTML + text, recipients in Bcc) and Slack delivery, with clear Slack formatting.
- Public archive on GitHub Pages for configs marked `public: true`.

### Engineering
- Installable package (`pyproject.toml`) with a `news-digest` command.
- CI: ruff lint and format, mypy type checks, 177 offline tests with 96% coverage, and a
  self-hosted coverage badge. Dockerfile for running it anywhere.

## Development history (before 1.0.0)

- 2026-12-29: per-user configs, email delivery, private configs in secrets, generic India
  defaults, Slack formatting fixes.
- 2026-12-26: first version: daily digests posted to Slack, RSS and Hacker News sources,
  topic presets, the tool-calling agent mode, MIT licence and docs.

[1.0.0]: https://github.com/PradipDKshirsagar/daily-news-digest/releases/tag/v1.0.0
