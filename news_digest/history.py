"""Remembers posted stories (by link and title) so they are not repeated on later days."""

import json
import time
from pathlib import Path

from .models import Article


def load(path: Path, days: int, now: float | None = None) -> dict[str, float]:
    """Returns {link or lowercased title: posted timestamp}, dropping entries older than `days`."""
    now = time.time() if now is None else now
    try:
        history = json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return {}
    if not isinstance(history, dict):
        return {}
    cutoff = now - days * 86400
    return {k: ts for k, ts in history.items() if isinstance(ts, (int, float)) and ts >= cutoff}


def save(path: Path, history: dict[str, float], posted: list[Article], now: float | None = None) -> None:
    now = time.time() if now is None else now
    updated = dict(history)
    for a in posted:
        updated[a.link] = now
        updated[a.title.lower()] = now
    path.write_text(json.dumps(updated, indent=1))


def is_seen(history: dict[str, float], article: Article) -> bool:
    return article.link in history or article.title.lower() in history
