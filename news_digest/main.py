import argparse
import contextlib
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from . import agent, config, delivery, history, metrics, site, sources, summarize, user_config
from .delivery import Target
from .models import Destination
from .user_config import ConfigError, Profile


def history_path(topic: config.Topic, profile_key: str = "default") -> Path:
    # The default profile keeps the original layout so existing history carries over
    if profile_key == "default":
        return config.HISTORY_DIR / f"{topic.slug}.json"
    return config.HISTORY_DIR / profile_key / f"{topic.slug}.json"


def webhook_for(topic: config.Topic, secret: str | None = None) -> str | None:
    """Resolves a Slack webhook: the named secret, otherwise SLACK_WEBHOOK_URL_<SLUG>,
    then SLACK_WEBHOOK_URL."""
    if secret:
        return user_config.resolve_secret(secret)
    return user_config.resolve_secret(topic.webhook_env) or user_config.resolve_secret("SLACK_WEBHOOK_URL")


def targets_for(topic: config.Topic, destinations: list[Destination]) -> tuple[list[Target], list[str]]:
    """Resolves configured destinations to (targets, missing secret names). With none
    configured, uses the default Slack chain."""
    if destinations:
        return delivery.resolve(destinations)
    url = webhook_for(topic)
    return ([Target("slack", url, "slack:default")] if url else []), []


@dataclass
class Outcome:
    """What run() produced: the digest, the article pool it cites, and whether it was delivered."""

    digest: str
    articles: list = field(default_factory=list)
    delivered: bool = False


def write_digest(topic, articles, seen, mode: str, client=None, m: metrics.TopicMetrics | None = None):
    """Returns (digest, cited, article pool). The pool can grow when the agent searches."""
    if m:
        m.mode = mode
    if mode == "agent":
        try:
            result = agent.run_agent(topic, articles, seen, client=client)
            if m:
                m.searches, m.reads, m.publish_attempts = result.searches, result.reads, result.publish_attempts
            return result.digest, result.cited, result.articles
        except Exception as e:
            print(f"[{topic.slug}] Agent failed ({type(e).__name__}: {e}); falling back to pipeline.")
            if m:
                m.fallback, m.mode = True, "agent→pipeline"
    prompt = summarize.build_prompt(topic, articles, date.today())
    digest, cited = summarize.validate(summarize.generate(prompt, client), articles)
    return digest, cited, articles


def run(
    topic: config.Topic,
    webhook_url: str | None = None,
    client=None,
    mode: str | None = None,
    history_file: Path | None = None,
    targets: list[Target] | None = None,
    m: metrics.TopicMetrics | None = None,
) -> Outcome:
    """Researches one topic and delivers it to every target (a bare webhook_url means one
    Slack target). History is saved if at least one delivery succeeds; failed deliveries
    are raised afterwards so they get reported."""
    if targets is None:
        targets = [Target("slack", webhook_url, "slack")] if webhook_url else []
    mode = mode or config.MODE
    path = history_file or history_path(topic)
    seen = history.load(path, config.HISTORY_DAYS)
    articles = sources.collect_articles(topic, seen)
    print(
        f"[{topic.slug}] Fetched {len(articles)} new articles "
        f"({sum(a.preferred for a in articles)} from preferred outlets, "
        f"{sum(bool(a.description) for a in articles)} with descriptions) "
        f"from the last {config.LOOKBACK_HOURS}h."
    )

    if articles:
        digest, cited, articles = write_digest(topic, articles, seen, mode, client, m)
    else:
        digest, cited = f"No new relevant news in the last {config.LOOKBACK_HOURS} hours.", []
    if m:
        m.articles, m.stories = len(articles), metrics.count_stories(digest)

    if not targets:
        print("\n[LOCAL TEST MODE - no delivery configured; history not saved]\n")
        print(f"=== Daily Digest: {topic.name} ===\n")
        print(summarize.render(digest, articles, slack=False))
        print()
        return Outcome(digest, articles)

    sent, errors = [], []
    for target in targets:
        try:
            delivery.send(target, topic.name, digest, articles)
            sent.append(target.label)
        except Exception as e:
            errors.append(f"{target.label}: {type(e).__name__}: {e}")
    if sent:
        path.parent.mkdir(parents=True, exist_ok=True)
        history.save(path, seen, cited)
        print(f"[{topic.slug}] Digest sent via {', '.join(sent)} ({len(cited)} articles recorded in history).")
    if errors:
        raise RuntimeError("Delivery failed: " + "; ".join(errors))
    return Outcome(digest, articles, delivered=bool(sent))


def dry_run(topic: config.Topic) -> None:
    """Shows what a topic would fetch, without calling Gemini or Slack."""
    articles = sources.collect_articles(topic, {})
    print(
        f"\n=== {topic.name} [{topic.slug}]: {len(articles)} articles "
        f"({sum(a.preferred for a in articles)} ★ preferred) ==="
    )
    for a in articles[:15]:
        print(f"  {'★' if a.preferred else ' '} {a.source[:22]:22} {a.title[:90]}")
    if not articles:
        print("  (nothing found: try broader 'queries', another 'region', or add 'outlet_feeds')")


def report_failure(topic: config.Topic, targets: list[Target] | str | None, error: Exception) -> None:
    """Prints the error and sends a best-effort alert to each target."""
    print(f"[{topic.slug}] Digest failed: {type(error).__name__}: {error}", file=sys.stderr)
    if isinstance(targets, str):
        targets = [Target("slack", targets, "slack")]
    text = f"⚠️ Daily digest '{topic.name}' failed: {type(error).__name__}: {str(error)[:300]}"
    for target in targets or []:
        with contextlib.suppress(Exception):  # that channel is failing too; the error is already printed
            delivery.send_alert(target, text)


def load_profiles(paths: list[Path] | None) -> tuple[list[Profile], list[str]]:
    """Loads the given config files, or every file in configs/ plus every DIGEST_CONFIG_<NAME>
    secret (a file with the same key wins). With no configs at all, falls back to the built-in
    topics. Returns (profiles, error messages)."""
    if paths:
        files, secrets = paths, {}
    else:
        files = user_config.config_files(config.CONFIG_DIR)
        file_keys = {user_config.slugify(f.stem) or "config" for f in files}
        secrets = {
            name: text
            for name, text in user_config.secret_configs().items()
            if user_config.secret_key(name) not in file_keys
        }
    if not files and not secrets:
        return [user_config.builtin_profile()], []
    profiles, errors = [], []
    for f in files:
        try:
            profiles.append(user_config.load_file(f))
        except ConfigError as e:
            errors.append(str(e))
    for name, text in secrets.items():
        try:
            profiles.append(user_config.load_text(text, user_config.secret_key(name), f"secret {name}"))
        except ConfigError as e:
            errors.append(str(e))
    return profiles, errors


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python digest_agent.py",
        description="Research and post daily news digests for the topics in configs/*.yaml.",
    )
    parser.add_argument("topics", nargs="*", help="only run these topic ids (default: all)")
    parser.add_argument(
        "--config",
        "-c",
        action="append",
        type=Path,
        metavar="FILE",
        help="use this config file instead of configs/*.yaml (repeatable)",
    )
    parser.add_argument(
        "--pipeline", action="store_true", help="one summarisation call per topic instead of the research agent"
    )
    parser.add_argument("--check", action="store_true", help="validate configs and list topics; no network calls")
    parser.add_argument("--dry-run", action="store_true", help="fetch and list articles per topic; no Gemini or Slack")
    parser.add_argument("--list-presets", action="store_true", help="list the built-in topics")
    parser.add_argument(
        "--send-test", action="store_true", help="send a short test message to every configured destination"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """Runs every topic of every config, or only the topic ids given on the command line.

    A broken config or a failing topic does not stop the others; the exit code is 1 if any failed.
    """
    args = parse_args(sys.argv[1:] if argv is None else list(argv))

    if args.list_presets:
        for t in config.TOPICS:
            print(f"{t.slug:8} {t.name}  (region {t.region})")
        return

    profiles, errors = load_profiles(args.config)
    for e in errors:
        print(f"Config error: {e}", file=sys.stderr)

    selected = [(p, t) for p in profiles for t in p.topics if not args.topics or t.slug in args.topics]
    unknown = set(args.topics) - {t.slug for _, t in selected}
    if unknown:
        known = sorted({t.slug for p in profiles for t in p.topics})
        raise SystemExit(f"Unknown topic(s): {', '.join(sorted(unknown))}. Available: {', '.join(known)}")

    if args.check:

        def describe(dests):
            return ", ".join(f"{d.kind}:{d.secret}" for d in dests) or "slack:(default)"

        for p in profiles:
            print(f"{p.name} ({p.key}): {len(p.topics)} topics, delivers to {describe(p.destinations)}")
            for t in p.topics:
                print(
                    f"  - {t.slug}: {t.name} | region {t.region} | {len(t.queries)} queries, "
                    f"{len(t.outlet_feeds)} feeds | delivers to {describe(p.destinations_for(t))}"
                )
        if errors:
            sys.exit(1)
        print("All configs are valid.")
        return

    import truststore

    # Verify TLS via the OS trust store (works behind corporate TLS-inspecting proxies,
    # whose CA certs fail Python 3.13+'s strict OpenSSL checks)
    truststore.inject_into_ssl()

    if args.dry_run:
        for _, topic in selected:
            dry_run(topic)
        sys.exit(1 if errors else 0)

    if args.send_test:
        ok = True
        for profile, topic in selected:
            targets, missing = targets_for(topic, profile.destinations_for(topic))
            for secret in missing:
                ok = False
                print(f"[{profile.key}/{topic.slug}] MISSING secret {secret}", file=sys.stderr)
            for target in targets:
                try:
                    delivery.send_alert(target, f"✅ Test message from Daily News Digest for '{topic.name}'.")
                    print(f"[{profile.key}/{topic.slug}] sent test via {target.label}")
                except Exception as e:
                    ok = False
                    print(f"[{profile.key}/{topic.slug}] FAILED via {target.label}: {e}", file=sys.stderr)
        sys.exit(0 if ok and not errors else 1)

    mode = "pipeline" if args.pipeline else config.MODE
    failed = [f"config: {e.split(':', 1)[0]}" for e in errors]
    # In GitHub Actions, DIGEST_SITE_DIR is the checkout of the public site (gh-pages branch)
    site_dir = Path(os.environ["DIGEST_SITE_DIR"]) if os.getenv("DIGEST_SITE_DIR") else None
    started = datetime.now(UTC)
    day = date.today().isoformat()
    rows = []
    for profile, topic in selected:
        targets, missing = targets_for(topic, profile.destinations_for(topic))
        for secret in missing:
            print(
                f"[{topic.slug}] WARNING: secret {secret} (from {profile.key}'s config) is not set; "
                "skipping that destination.",
                file=sys.stderr,
            )
        if missing and not targets:
            print(f"[{topic.slug}] No destination is set up, so the digest will be printed instead.", file=sys.stderr)
        m = metrics.TopicMetrics(profile.key, topic.slug, topic.name, public=profile.public)
        rows.append(m)
        metrics.set_current(m)
        t0 = time.monotonic()
        try:
            outcome = run(topic, mode=mode, history_file=history_path(topic, profile.key), targets=targets, m=m)
            if site_dir and profile.public and outcome and outcome.delivered:
                site.save_digest(site_dir, day, topic.slug, topic.name, outcome.digest, outcome.articles)
        except Exception as e:
            m.status, m.error = "failed", f"{type(e).__name__}: {str(e)[:200]}"
            report_failure(topic, targets, e)
            failed.append(f"{profile.key}/{topic.slug}")
        finally:
            m.seconds = round(time.monotonic() - t0, 1)
            metrics.set_current(None)

    metrics.write_job_summary(metrics.summary_markdown(rows, day))
    if site_dir:
        metrics.save_public(rows, site_dir / "data" / "runs" / f"{started:%Y-%m-%dT%H%M%S}.json", day)
        site.build(site_dir)

    if failed:
        print(f"Failed: {', '.join(failed)}", file=sys.stderr)
        sys.exit(1)
