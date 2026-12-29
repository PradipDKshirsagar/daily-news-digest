"""Loads per-user YAML configs: each file in configs/ is one user's set of digests.

A minimal config:

    slack_webhook: SLACK_WEBHOOK_URL_ASHA   # name of a secret, never the URL itself
    topics:
      - preset: mpsc                         # a built-in topic
      - name: Cricket                        # a custom topic
        queries: [India cricket, IPL]

See configs/examples/ for a fully commented example.
"""

import difflib
import json
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml

from . import config
from .config import Topic

PROFILE_KEYS = {"name", "slack_webhook", "topics"}
TOPIC_KEYS = {
    "preset", "name", "slug", "focus", "queries", "region", "language",
    "outlet_feeds", "preferred_sources", "hn_keywords", "slack_webhook",
}
SECRET_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Profile:
    """One user's digests, loaded from one config file."""

    key: str  # file stem, e.g. "asha"; "default" keeps the original history layout
    name: str  # display name
    topics: list[Topic]
    webhook_secret: str | None = None  # profile-wide secret name
    topic_webhooks: dict[str, str] = field(default_factory=dict)  # slug -> secret name

    def secret_for(self, topic: Topic) -> str | None:
        return self.topic_webhooks.get(topic.slug) or self.webhook_secret


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def unknown_key_error(where: str, key: str, allowed: set[str]) -> ConfigError:
    hint = difflib.get_close_matches(key, sorted(allowed), n=1)
    suggestion = f" Did you mean '{hint[0]}'?" if hint else f" Allowed: {', '.join(sorted(allowed))}."
    return ConfigError(f"{where}: unknown key '{key}'.{suggestion}")


def string_list(where: str, key: str, value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ConfigError(f"{where}: '{key}' must be a list of non-empty text values.")
    return [v.strip() for v in value]


def secret_name(where: str, value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}: 'slack_webhook' must be the name of a secret.")
    value = value.strip()
    if value.startswith("http"):
        raise ConfigError(
            f"{where}: 'slack_webhook' looks like a URL. Never put the webhook URL in a config "
            "file (it is a password). Store it as a secret, e.g. SLACK_WEBHOOK_URL_ASHA, and "
            "put that name here."
        )
    if not SECRET_NAME.match(value):
        raise ConfigError(f"{where}: '{value}' is not a valid secret name (letters, digits, _).")
    return value


def parse_topic(raw, where: str) -> tuple[Topic, str | None]:
    """Builds a Topic from one YAML entry. Returns (topic, topic-level secret name)."""
    if isinstance(raw, str):  # "- crypto" is shorthand for "- preset: crypto"
        raw = {"preset": raw}
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: each topic must be a mapping like 'name: ...' or 'preset: ...'.")
    for key in raw:
        if key not in TOPIC_KEYS:
            raise unknown_key_error(where, str(key), TOPIC_KEYS)

    fields: dict = {}
    if "preset" in raw:
        presets = {t.slug: t for t in config.TOPICS}
        base = presets.get(raw["preset"])
        if base is None:
            raise ConfigError(f"{where}: unknown preset '{raw['preset']}'. Available: {', '.join(presets)}.")
    else:
        base = None
        if not isinstance(raw.get("name"), str) or not raw["name"].strip():
            raise ConfigError(f"{where}: a custom topic needs a 'name' (or use 'preset').")

    if "name" in raw:
        if not isinstance(raw["name"], str) or not raw["name"].strip():
            raise ConfigError(f"{where}: 'name' must be text.")
        fields["name"] = raw["name"].strip()
    for key in ("queries", "preferred_sources", "hn_keywords"):
        if key in raw:
            fields[key] = string_list(where, key, raw[key])
    if "outlet_feeds" in raw:
        feeds = raw["outlet_feeds"]
        if not isinstance(feeds, dict) or not all(
            isinstance(k, str) and isinstance(v, str) and v.startswith(("http://", "https://"))
            for k, v in feeds.items()
        ):
            raise ConfigError(f"{where}: 'outlet_feeds' must map outlet names to feed URLs (https://...).")
        fields["outlet_feeds"] = dict(feeds)
    if "region" in raw:
        if raw["region"] not in config.REGIONS:
            raise ConfigError(f"{where}: unknown region '{raw['region']}'. Available: {', '.join(config.REGIONS)}.")
        fields["region"] = raw["region"]
    if "focus" in raw:
        if not isinstance(raw["focus"], str) or not raw["focus"].strip():
            raise ConfigError(f"{where}: 'focus' must be text.")
        fields["focus"] = " ".join(raw["focus"].split())

    name = fields.get("name") or base.name
    if "slug" in raw:
        slug = str(raw["slug"]).strip().lower()
    elif base and "name" not in raw:
        slug = base.slug
    else:
        slug = slugify(name)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug or ""):
        raise ConfigError(
            f"{where}: can't make a short id from the name '{name}'. Add 'slug: something' "
            "(lowercase letters, digits and dashes)."
        )
    fields["slug"] = slug

    if base:
        topic = replace(base, **fields)
    else:
        topic = Topic(
            slug=slug,
            name=name,
            focus=fields.get("focus") or f"The most significant news about {name}. Skip fluff, ads and opinion pieces.",
            queries=fields.get("queries", []),
            outlet_feeds=fields.get("outlet_feeds", {}),
            preferred_sources=fields.get("preferred_sources", list(config.DEFAULT_PREFERRED_SOURCES)),
            region=fields.get("region", "US"),
            hn_keywords=fields.get("hn_keywords", []),
        )

    if "language" in raw:
        if not isinstance(raw["language"], str) or not raw["language"].strip():
            raise ConfigError(f"{where}: 'language' must be text, e.g. English or Marathi.")
        topic = replace(topic, focus=f"{topic.focus} Write the digest in {raw['language'].strip()}.")

    if not topic.queries and not topic.outlet_feeds:
        raise ConfigError(f"{where}: add 'queries' (search words) or 'outlet_feeds' so the agent has news to read.")

    secret = secret_name(where, raw["slack_webhook"]) if "slack_webhook" in raw else None
    return topic, secret


def parse_profile(data, key: str, source: str = "") -> Profile:
    source = source or key
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: the file must contain 'topics:' with a list of topics.")
    for k in data:
        if k not in PROFILE_KEYS:
            raise unknown_key_error(source, str(k), PROFILE_KEYS)
    raw_topics = data.get("topics")
    if not isinstance(raw_topics, list) or not raw_topics:
        raise ConfigError(f"{source}: 'topics' must be a non-empty list.")

    topics, topic_webhooks = [], {}
    for n, raw in enumerate(raw_topics, 1):
        label = raw.get("name") or raw.get("preset") if isinstance(raw, dict) else raw
        topic, secret = parse_topic(raw, f"{source}: topic {n}" + (f" ({label})" if label else ""))
        if any(t.slug == topic.slug for t in topics):
            raise ConfigError(f"{source}: two topics share the id '{topic.slug}'. Give one a different 'slug'.")
        topics.append(topic)
        if secret:
            topic_webhooks[topic.slug] = secret

    webhook = secret_name(source, data["slack_webhook"]) if "slack_webhook" in data else None
    name = data.get("name") if isinstance(data.get("name"), str) else key
    return Profile(key=key, name=name, topics=topics, webhook_secret=webhook, topic_webhooks=topic_webhooks)


def load_file(path: Path) -> Profile:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark else ""
        raise ConfigError(f"{path}: not valid YAML{where}: {getattr(e, 'problem', e)}") from None
    except OSError as e:
        raise ConfigError(f"{path}: {e.strerror}") from None
    key = slugify(path.stem) or "config"
    return parse_profile(data, key, str(path))


def config_files(directory: Path) -> list[Path]:
    """Top-level *.yaml / *.yml files only, so configs/examples/ is never run."""
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.iterdir() if p.suffix in (".yaml", ".yml") and p.is_file())


def builtin_profile() -> Profile:
    """Used when there are no config files: all built-in topics, original webhook behaviour."""
    return Profile(key="default", name="default", topics=list(config.TOPICS))


def resolve_secret(name: str) -> str | None:
    """Reads a secret from the environment, or from DIGEST_SECRETS (GitHub's toJSON(secrets))."""
    value = os.getenv(name)
    if value:
        return value
    try:
        secrets = json.loads(os.getenv("DIGEST_SECRETS") or "{}")
    except ValueError:
        return None
    value = secrets.get(name) if isinstance(secrets, dict) else None
    return value or None
