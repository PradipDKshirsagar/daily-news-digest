import os
import sys
from datetime import date

from . import config, history, slack, sources, summarize


def history_path(topic: config.Topic):
    return config.HISTORY_DIR / f"{topic.slug}.json"


def webhook_for(topic: config.Topic) -> str | None:
    return os.getenv(topic.webhook_env) or os.getenv("SLACK_WEBHOOK_URL")


def run(topic: config.Topic, webhook_url: str | None, client=None) -> None:
    path = history_path(topic)
    seen = history.load(path, config.HISTORY_DAYS)
    articles = sources.collect_articles(topic, seen)
    print(
        f"[{topic.slug}] Fetched {len(articles)} new articles "
        f"({sum(a.preferred for a in articles)} from preferred outlets, "
        f"{sum(bool(a.description) for a in articles)} with descriptions) "
        f"from the last {config.LOOKBACK_HOURS}h."
    )

    if articles:
        prompt = summarize.build_prompt(topic, articles, date.today())
        digest, cited = summarize.validate(summarize.generate(prompt, client), articles)
    else:
        digest, cited = f"No new relevant news in the last {config.LOOKBACK_HOURS} hours.", []

    if not webhook_url:
        print(f"\n[LOCAL TEST MODE - no {topic.webhook_env} or SLACK_WEBHOOK_URL set; "
              "history not saved]\n")
        print(f"=== Daily Digest: {topic.name} ===\n")
        print(summarize.render(digest, articles, slack=False))
        print()
        return

    header = f"*Daily Digest: {summarize.slack_escape(topic.name)}*"
    slack.post(webhook_url, f"{header}\n\n{summarize.render(digest, articles, slack=True)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    history.save(path, seen, cited)
    print(f"[{topic.slug}] Digest sent to Slack ({len(cited)} articles recorded in history).")


def report_failure(topic: config.Topic, webhook_url: str | None, error: Exception) -> None:
    print(f"[{topic.slug}] Digest failed: {type(error).__name__}: {error}", file=sys.stderr)
    if not webhook_url:
        return
    try:
        slack.post(
            webhook_url,
            f":warning: Daily digest *{summarize.slack_escape(topic.name)}* failed: "
            f"{type(error).__name__}: {summarize.slack_escape(str(error)[:300])}",
            attempts=1,
        )
    except Exception:
        pass  # Slack itself is failing; the error is already printed


def main(argv: list[str] | None = None) -> None:
    """Runs every topic, or only the slugs given on the command line.

    One topic failing does not stop the others; the exit code is 1 if any failed.
    """
    import truststore

    # Verify TLS via the OS trust store (works behind corporate TLS-inspecting proxies,
    # whose CA certs fail Python 3.13+'s strict OpenSSL checks)
    truststore.inject_into_ssl()

    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in ("-h", "--help"):
        print(f"Usage: python digest_agent.py [topic ...]\nTopics: "
              f"{', '.join(t.slug for t in config.TOPICS)} (default: all)")
        return

    failed = []
    for topic in config.get_topics(args):
        webhook_url = webhook_for(topic)
        try:
            run(topic, webhook_url)
        except Exception as e:
            report_failure(topic, webhook_url, e)
            failed.append(topic.slug)

    if failed:
        print(f"Failed topics: {', '.join(failed)}", file=sys.stderr)
        sys.exit(1)
