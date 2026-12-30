"""Loads per-user YAML configs: each file in configs/ is one user's set of digests. A config
can also live in a DIGEST_CONFIG_<NAME> secret instead, to keep it out of the public repo.

A minimal config:

    deliver:                                 # names of secrets, never raw addresses
      - email: PRADIP_EMAIL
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
from .models import Destination

PROFILE_KEYS = {"name", "public", "slack_webhook", "deliver", "topics"}
TOPIC_KEYS = {
    "preset",
    "name",
    "slug",
    "focus",
    "queries",
    "region",
    "language",
    "outlet_feeds",
    "preferred_sources",
    "hn_keywords",
    "slack_webhook",
    "deliver",
}
DELIVERY_KINDS = ("slack", "email")
SECRET_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Profile:
    """One user's digests, loaded from one config file."""

    key: str  # file stem, e.g. "pradip"; "default" keeps the original history layout
    name: str  # display name
    topics: list[Topic]
    destinations: list[Destination] = field(default_factory=list)  # profile-wide
    topic_destinations: dict[str, list[Destination]] = field(default_factory=dict)  # per slug
    public: bool = False  # archive these digests on the public site (never for private configs)

    def destinations_for(self, topic: Topic) -> list[Destination]:
        """A topic's own destinations replace the profile's. Empty means the default
        Slack chain (SLACK_WEBHOOK_URL_<SLUG>, then SLACK_WEBHOOK_URL)."""
        return self.topic_destinations.get(topic.slug) or self.destinations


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


SECRET_EXAMPLES = {"slack": "SLACK_WEBHOOK_URL_PRADIP", "email": "PRADIP_EMAIL"}


def secret_name(where: str, value, kind: str = "slack") -> str:
    example = SECRET_EXAMPLES[kind]
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}: '{kind}' must be the name of a secret, e.g. {example}.")
    value = value.strip()
    raw = value.startswith("http") and "a URL" or "@" in value and "an email address"
    if raw:
        raise ConfigError(
            f"{where}: '{kind}' looks like {raw}. This repo is public, so never put addresses "
            f"in a config file. Store it as a secret, e.g. {example}, and put that name here."
        )
    if not SECRET_NAME.match(value):
        raise ConfigError(f"{where}: '{value}' is not a valid secret name (letters, digits, _).")
    return value


def parse_destinations(where: str, raw: dict) -> list[Destination]:
    """Reads 'deliver' (a list of {kind: SECRET}) plus the 'slack_webhook' shorthand."""
    out = []
    if "slack_webhook" in raw:
        out.append(Destination("slack", secret_name(where, raw["slack_webhook"], "slack")))
    if "deliver" in raw:
        items = raw["deliver"]
        if isinstance(items, dict):
            items = [items]
        if not isinstance(items, list) or not items:
            raise ConfigError(f"{where}: 'deliver' must be a list like '- email: PRADIP_EMAIL'.")
        for item in items:
            if not isinstance(item, dict) or len(item) != 1:
                raise ConfigError(
                    f"{where}: each 'deliver' entry must be one of "
                    f"{', '.join(f'{k}: SECRET_NAME' for k in DELIVERY_KINDS)}."
                )
            [(kind, value)] = item.items()
            if kind not in DELIVERY_KINDS:
                raise unknown_key_error(f"{where}: deliver", str(kind), set(DELIVERY_KINDS))
            out.append(Destination(kind, secret_name(where, value, kind)))
    return list(dict.fromkeys(out))


def parse_topic(raw, where: str) -> tuple[Topic, list[Destination]]:
    """Builds a Topic from one YAML entry. Returns (topic, topic-level destinations)."""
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

    name = fields.get("name") or (base.name if base else "")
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

    return topic, parse_destinations(where, raw)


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

    topics: list[Topic] = []
    topic_destinations: dict[str, list[Destination]] = {}
    for n, raw in enumerate(raw_topics, 1):
        label = raw.get("name") or raw.get("preset") if isinstance(raw, dict) else raw
        topic, dests = parse_topic(raw, f"{source}: topic {n}" + (f" ({label})" if label else ""))
        if any(t.slug == topic.slug for t in topics):
            raise ConfigError(f"{source}: two topics share the id '{topic.slug}'. Give one a different 'slug'.")
        topics.append(topic)
        if dests:
            topic_destinations[topic.slug] = dests

    name = data["name"] if isinstance(data.get("name"), str) else key
    public = data.get("public", False)
    if not isinstance(public, bool):
        raise ConfigError(f"{source}: 'public' must be true or false.")
    return Profile(
        key=key,
        name=name,
        topics=topics,
        destinations=parse_destinations(source, data),
        topic_destinations=topic_destinations,
        public=public,
    )


def load_text(text: str, key: str, source: str) -> Profile:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark else ""
        raise ConfigError(f"{source}: not valid YAML{where}: {getattr(e, 'problem', e)}") from None
    return parse_profile(data, key, source)


def load_file(path: Path) -> Profile:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise ConfigError(f"{path}: {e.strerror}") from None
    return load_text(text, slugify(path.stem) or "config", str(path))


SECRET_CONFIG_PREFIX = "DIGEST_CONFIG_"


def secret_configs() -> dict[str, str]:
    """Configs kept out of the repo: each DIGEST_CONFIG_<NAME> secret (environment variable or
    DIGEST_SECRETS entry) holds a whole YAML config. Returns {secret name: YAML text}."""
    found = {}
    try:
        secrets = json.loads(os.getenv("DIGEST_SECRETS") or "{}")
    except ValueError:
        secrets = {}
    sources = [secrets.items() if isinstance(secrets, dict) else [], os.environ.items()]
    for items in sources:  # environment last, so it wins
        for name, value in items:
            if name.startswith(SECRET_CONFIG_PREFIX) and isinstance(value, str) and value.strip():
                found[name] = value
    return dict(sorted(found.items()))


def secret_key(secret: str) -> str:
    """DIGEST_CONFIG_PRADIP -> pradip, the same key a configs/pradip.yaml file would get."""
    return slugify(secret[len(SECRET_CONFIG_PREFIX) :]) or "config"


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
