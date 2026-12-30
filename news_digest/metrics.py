"""Per-topic run metrics: articles, tool calls, stories, model calls, tokens and time.

main.py creates one TopicMetrics per topic and makes it current while the topic runs; the
Gemini call sites (agent.ModelCaller, summarize.generate) report token usage with
record_usage(). At the end of a run, summary_markdown() goes to the GitHub Actions job page
and public topics are saved as JSON for the site's stats.
"""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class TopicMetrics:
    profile: str
    slug: str
    name: str
    public: bool = False
    mode: str = ""  # agent, pipeline, or agent→pipeline after a fallback
    articles: int = 0  # candidates given to the model (after search: the final pool)
    searches: int = 0
    reads: int = 0
    publish_attempts: int = 0
    stories: int = 0
    fallback: bool = False
    model_calls: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0  # visible output plus thinking tokens
    seconds: float = 0.0
    status: str = "ok"  # ok, failed
    error: str = ""

    @property
    def tool_calls(self) -> int:
        return self.searches + self.reads

    @property
    def self_corrected(self) -> bool:
        return self.publish_attempts > 1


_current: TopicMetrics | None = None


def set_current(m: TopicMetrics | None) -> None:
    global _current
    _current = m


def record_usage(response) -> None:
    """Adds one model call and its token counts (if the response reports them)."""
    if _current is None:
        return
    _current.model_calls += 1
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return
    _current.prompt_tokens += getattr(usage, "prompt_token_count", 0) or 0
    _current.output_tokens += (getattr(usage, "candidates_token_count", 0) or 0) + (
        getattr(usage, "thoughts_token_count", 0) or 0
    )


def count_stories(digest: str) -> int:
    return sum(1 for line in digest.split("\n") if line.startswith("•"))


def totals(rows: list[TopicMetrics]) -> dict:
    return {
        "topics": len(rows),
        "failed": sum(r.status != "ok" for r in rows),
        "articles": sum(r.articles for r in rows),
        "searches": sum(r.searches for r in rows),
        "reads": sum(r.reads for r in rows),
        "tool_calls": sum(r.tool_calls for r in rows),
        "stories": sum(r.stories for r in rows),
        "fallbacks": sum(r.fallback for r in rows),
        "self_corrections": sum(r.self_corrected for r in rows),
        "model_calls": sum(r.model_calls for r in rows),
        "prompt_tokens": sum(r.prompt_tokens for r in rows),
        "output_tokens": sum(r.output_tokens for r in rows),
        "seconds": round(sum(r.seconds for r in rows), 1),
    }


def summary_markdown(rows: list[TopicMetrics], day: str) -> str:
    """A job-summary table. Private profiles' topics are collapsed into one row per profile,
    because Actions job summaries of a public repo are public."""
    lines = [
        f"## Daily digest · {day}",
        "",
        "| Topic | Status | Articles | Searches | Reads | Stories | Fallback | Model calls | Tokens in / out | Time |",
        "|---|---|--:|--:|--:|--:|---|--:|--:|--:|",
    ]

    def row(label, rs):
        t = totals(rs)
        status = "✅" if not t["failed"] else f"❌ {t['failed']} failed"
        fallback = "yes" if t["fallbacks"] else "no"
        if len(rs) == 1 and rs[0].self_corrected:
            status += " (self-corrected)"
        lines.append(
            f"| {label} | {status} | {t['articles']} | {t['searches']} | {t['reads']} | {t['stories']} | "
            f"{fallback} | {t['model_calls']} | {t['prompt_tokens']:,} / {t['output_tokens']:,} | {t['seconds']}s |"
        )

    private: dict[str, list[TopicMetrics]] = {}
    for r in rows:
        if r.public:
            row(f"`{r.slug}`", [r])
        else:
            private.setdefault(r.profile, []).append(r)
    for profile, rs in private.items():
        row(f"private config ({len(rs)} topic{'s' if len(rs) != 1 else ''})", rs)
    if rows:
        row("**Total**", rows)
    return "\n".join(lines) + "\n"


def write_job_summary(text: str) -> None:
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


def save_public(rows: list[TopicMetrics], path: Path, day: str) -> None:
    """Saves the public topics' metrics (never private ones) for the site's stats page."""
    public = [r for r in rows if r.public]
    if not public:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"date": day, "topics": [asdict(r) for r in public], "totals": totals(public)}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
