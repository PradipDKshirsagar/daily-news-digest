"""Public archive of digests, published with GitHub Pages.

Only configs marked `public: true` are archived (configs/default.yaml is; private configs never
are). Each delivered digest is saved as JSON under <site>/data/<date>/<slug>.json, run metrics
under <site>/data/runs/<date>.json, and build() turns them into static HTML:

    index.html          latest digests, 30-day stats, evaluation trend, links to every day
    days/<date>.html    one day's digests

Run:  python -m news_digest.site <site dir>
"""

import html
import json
import sys
from datetime import date
from pathlib import Path

from . import summarize
from .models import Article

STATS_DAYS = 30


# --- saving ---


def digest_record(day: str, slug: str, name: str, digest: str, articles: list[Article]) -> dict:
    stories = []
    for headline, summary, ids in summarize.parse_bullets(digest):
        if not headline:
            continue  # e.g. "No new relevant news..."
        cited = summarize.cited_sources("".join(f"[#{i}]" for i in ids if i < len(articles)), articles)
        stories.append(
            {
                "headline": headline,
                "summary": summary,
                "sources": [{"name": a.source, "url": a.link} for a in cited],
            }
        )
    return {"date": day, "slug": slug, "name": name, "stories": stories}


def save_digest(site_dir: Path, day: str, slug: str, name: str, digest: str, articles: list[Article]) -> Path:
    """Saves a day's digest. A second run on the same day adds its stories after the first
    run's (it only has stories not posted yet), rather than replacing them."""
    path = site_dir / "data" / day / f"{slug}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = digest_record(day, slug, name, digest, articles)
    if path.exists():
        earlier = json.loads(path.read_text(encoding="utf-8")).get("stories", [])
        headlines = {s["headline"] for s in earlier}
        record["stories"] = earlier + [s for s in record["stories"] if s["headline"] not in headlines]
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# --- loading ---


def load_days(site_dir: Path) -> dict[str, list[dict]]:
    """{date: [digest records]}, newest date first."""
    days = {}
    data = site_dir / "data"
    if not data.is_dir():
        return {}
    for d in sorted((p for p in data.iterdir() if p.is_dir() and p.name not in ("runs", "evals")), reverse=True):
        records = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(d.glob("*.json"))]
        if records:
            days[d.name] = records
    return days


def load_runs(site_dir: Path) -> list[dict]:
    runs = site_dir / "data" / "runs"
    if not runs.is_dir():
        return []
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted(runs.glob("*.json"), reverse=True)]


def load_evals(site_dir: Path) -> list[dict]:
    """Evaluation reports (python -m evals run), newest first."""
    evals = site_dir / "data" / "evals"
    if not evals.is_dir():
        return []
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted(evals.glob("*.json"), reverse=True)]


# --- rendering ---

CSS = """
:root{--bg:#0b1020;--card:#141b2f;--text:#e6e9f2;--muted:#8b94ab;--accent:#f59e0b;--line:#24304d}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font:16px/1.55 -apple-system,Segoe UI,Roboto,Arial,sans-serif}
main{max-width:860px;margin:0 auto;padding:32px 20px 64px}
a{color:var(--accent)}h1{margin:0 0 4px;font-size:28px}h2{margin:36px 0 12px;font-size:21px}
.muted{color:var(--muted)}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;
padding:18px 20px;margin:14px 0}.card h3{margin:0 0 10px;font-size:18px}
.story{margin:0 0 12px}.story:last-child{margin:0}.src{font-size:14px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.stat b{display:block;font-size:24px}.stat span{color:var(--muted);font-size:13px}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{padding:6px 8px;border-bottom:1px solid var(--line);
text-align:right}th:first-child,td:first-child{text-align:left}.days a{margin-right:12px;display:inline-block}
"""

REPO = "https://github.com/PradipDKshirsagar/daily-news-digest"


def esc(text) -> str:
    return html.escape(str(text), quote=True)


def safe_url(url: str) -> str:
    return url if url.startswith(("https://", "http://")) else "#"


def render_digest(record: dict) -> str:
    stories = (
        "".join(
            f'<p class="story">• <b>{esc(s["headline"])}</b>'
            + (f" — {esc(s['summary'])}" if s["summary"] else "")
            + ' <span class="src">'
            + " · ".join(f'<a href="{esc(safe_url(src["url"]))}">{esc(src["name"])}</a>' for src in s["sources"])
            + "</span></p>"
            for s in record["stories"]
        )
        or '<p class="muted">No new relevant news.</p>'
    )
    return f'<section class="card"><h3>{esc(record["name"])}</h3>{stories}</section>'


def page(title: str, body: str, root: str = "") -> str:
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)}</title><style>{CSS}</style></head><body><main>{body}"
        f'<p class="muted" style="margin-top:40px">Researched and written by the '
        f'<a href="{REPO}">Daily News Digest agent</a>, an open-source AI research agent. '
        f'Every story links to its sources. <a href="{root}index.html">All days</a></p>'
        f"</main></body></html>"
    )


def stats_html(runs: list[dict]) -> str:
    recent = runs[:STATS_DAYS]
    if not recent:
        return ""
    keys = ("articles", "tool_calls", "stories", "fallbacks", "self_corrections", "model_calls")
    total = {k: sum(r["totals"].get(k, 0) for r in recent) for k in keys}
    tokens = sum(r["totals"].get("prompt_tokens", 0) + r["totals"].get("output_tokens", 0) for r in recent)
    tiles = [
        (len(recent), "run" if len(recent) == 1 else "runs"),
        (f"{total['articles']:,}", "articles screened"),
        (f"{total['tool_calls']:,}", "agent tool calls"),
        (f"{total['stories']:,}", "stories published"),
        (total["self_corrections"], "self-corrections"),
        (total["fallbacks"], "fallbacks"),
        (f"{tokens / max(total['stories'], 1):,.0f}", "tokens per story"),
    ]
    rows = "".join(
        f"<tr><td>{esc(r['date'])}</td><td>{r['totals']['articles']}</td><td>{r['totals']['searches']}</td>"
        f"<td>{r['totals']['reads']}</td><td>{r['totals']['stories']}</td><td>{r['totals']['fallbacks']}</td>"
        f"<td>{r['totals']['prompt_tokens'] + r['totals']['output_tokens']:,}</td>"
        f"<td>{r['totals']['seconds']}s</td></tr>"
        for r in recent
    )
    return (
        f'<h2>{"Last run" if len(recent) == 1 else f"Last {len(recent)} runs"}</h2><div class="stats">'
        + "".join(f'<div class="stat"><b>{v}</b><span>{esc(label)}</span></div>' for v, label in tiles)
        + "</div><table><tr><th>Date</th><th>Articles</th><th>Searches</th><th>Reads</th><th>Stories</th>"
        f"<th>Fallbacks</th><th>Tokens</th><th>Time</th></tr>{rows}</table>"
    )


def evals_html(reports: list[dict]) -> str:
    """Trend table: one row per evaluation run, agent vs single call."""
    if not reports:
        return ""

    def cell(value, suffix=""):
        if value is None:
            return "–"
        if isinstance(value, (int, float)) and abs(value) >= 100:
            return f"{value:,.0f}{suffix}"
        return f"{value}{suffix}"

    rows = ""
    for r in reports:
        a, p = r["summary"].get("agent", {}), r["summary"].get("pipeline", {})
        rows += (
            f"<tr><td>{esc(r.get('date', ''))}</td>"
            f"<td>{cell(a.get('first_try_valid_pct'), '%')}</td>"
            f"<td>{cell(a.get('relevance'))} / {cell(p.get('relevance'))}</td>"
            f"<td>{cell(a.get('grounded_yes_pct'), '%')} / {cell(p.get('grounded_yes_pct'), '%')}</td>"
            f"<td>{cell(a.get('stories'))} / {cell(p.get('stories'))}</td>"
            f"<td>{cell(a.get('tokens_per_digest'))} / {cell(p.get('tokens_per_digest'))}</td></tr>"
        )
    return (
        "<h2>Evaluation: research agent vs single call</h2>"
        '<p class="muted">Each run writes every topic both ways from the same article snapshot; a separate '
        "model judges relevance (1–5) and whether every claim is supported. "
        f'<a href="{REPO}#-evaluation-agent-vs-single-call-pipeline">Method</a></p>'
        "<table><tr><th>Date</th><th>Agent: valid citations, 1st try</th><th>Relevance (agent / single)</th>"
        "<th>Fully grounded</th><th>Stories</th><th>Tokens per digest</th></tr>"
        f"{rows}</table>"
    )


def pretty_day(day: str) -> str:
    try:
        return date.fromisoformat(day).strftime("%A, %d %B %Y")
    except ValueError:
        return day


def build(site_dir: Path) -> list[Path]:
    """Writes index.html and days/<date>.html from the saved data. Returns the pages written."""
    site_dir = Path(site_dir)
    days, runs, evals = load_days(site_dir), load_runs(site_dir), load_evals(site_dir)
    (site_dir / "days").mkdir(parents=True, exist_ok=True)
    (site_dir / ".nojekyll").write_text("", encoding="utf-8")
    written = []
    for day, records in days.items():
        path = site_dir / "days" / f"{day}.html"
        body = f'<h1>Daily Digest</h1><p class="muted">{esc(pretty_day(day))}</p>' + "".join(
            map(render_digest, records)
        )
        path.write_text(page(f"Daily Digest · {day}", body, root="../"), encoding="utf-8")
        written.append(path)

    latest = next(iter(days.items()), None)
    body = (
        "<h1>📰 Daily News Digest</h1>"
        '<p class="muted">Every morning an AI research agent reads hundreds of Indian news articles, '
        "checks its sources with tools, and publishes the stories that matter, each linked to its source. "
        f'<a href="{REPO}">How it works</a></p>'
    )
    if latest:
        day, records = latest
        body += f"<h2>{esc(pretty_day(day))}</h2>" + "".join(map(render_digest, records))
    else:
        body += '<p class="muted">No digests yet.</p>'
    body += stats_html(runs)
    body += evals_html(evals)
    if days:
        body += (
            '<h2>Archive</h2><p class="days">'
            + "".join(f'<a href="days/{esc(d)}.html">{esc(d)}</a>' for d in days)
            + "</p>"
        )
    index = site_dir / "index.html"
    index.write_text(page("Daily News Digest", body), encoding="utf-8")
    written.append(index)
    return written


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m news_digest.site <site dir>")
    pages = build(Path(sys.argv[1]))
    print(f"Built {len(pages)} pages in {sys.argv[1]}")
