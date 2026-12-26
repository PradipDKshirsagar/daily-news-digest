import os
import sys
from datetime import date

from . import config, history, slack, sources, summarize


def run(webhook_url: str | None, client=None) -> None:
    seen = history.load(config.HISTORY_FILE, config.HISTORY_DAYS)
    articles = sources.collect_articles(seen)
    print(
        f"Fetched {len(articles)} new articles "
        f"({sum(a.preferred for a in articles)} from preferred outlets, "
        f"{sum(bool(a.description) for a in articles)} with descriptions) "
        f"from the last {config.LOOKBACK_HOURS}h."
    )

    if articles:
        prompt = summarize.build_prompt(config.TOPIC, articles, date.today())
        digest, cited = summarize.validate(summarize.generate(prompt, client), articles)
    else:
        digest, cited = f"No new relevant news in the last {config.LOOKBACK_HOURS} hours.", []

    if not webhook_url:
        print("\n[LOCAL TEST MODE - No SLACK_WEBHOOK_URL set; history not saved]\n")
        print(summarize.render(digest, articles, slack=False))
        return

    header = f"*Daily Digest: {summarize.slack_escape(config.TOPIC)}*"
    slack.post(webhook_url, f"{header}\n\n{summarize.render(digest, articles, slack=True)}")
    history.save(config.HISTORY_FILE, seen, cited)
    print(f"Digest sent to Slack successfully ({len(cited)} articles recorded in history).")


def main() -> None:
    import truststore

    # Verify TLS via the OS trust store (works behind corporate TLS-inspecting proxies,
    # whose CA certs fail Python 3.13+'s strict OpenSSL checks)
    truststore.inject_into_ssl()

    webhook_url = os.getenv("SLACK_WEBHOOK_URL")
    try:
        run(webhook_url)
    except Exception as e:
        print(f"Digest failed: {type(e).__name__}: {e}", file=sys.stderr)
        if webhook_url:
            try:
                slack.post(
                    webhook_url,
                    f":warning: Daily digest failed: {type(e).__name__}: "
                    f"{summarize.slack_escape(str(e)[:300])}",
                    attempts=1,
                )
            except Exception:
                pass  # Slack itself is failing; the error is already printed
        sys.exit(1)
