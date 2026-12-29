"""Delivers a digest to Slack, email or Telegram.

Configs name *secrets*, never raw addresses (the repo is public):

    deliver:
      - slack: SLACK_WEBHOOK_URL_PRADIP        # secret = Slack incoming-webhook URL
      - email: PRADIP_EMAIL                    # secret = one or more addresses, comma-separated
      - telegram: PRADIP_TELEGRAM_CHAT_ID      # secret = Telegram chat id

Shared sender settings, set once as secrets:
    email:    SMTP_USER, SMTP_PASSWORD (e.g. a Gmail app password), optional SMTP_HOST
              (default smtp.gmail.com), SMTP_PORT (465 = SSL, 587 = STARTTLS), EMAIL_FROM
    telegram: TELEGRAM_BOT_TOKEN (from @BotFather)
"""

import html
import smtplib
import ssl
import time
from dataclasses import dataclass
from datetime import date
from email.message import EmailMessage

import requests

from . import slack, summarize
from .models import Article, Destination
from .user_config import resolve_secret

KINDS = ("slack", "email", "telegram")
TELEGRAM_API = "https://api.telegram.org"
TELEGRAM_LIMIT = 4000  # Telegram allows 4096 characters per message; leave headroom


@dataclass(frozen=True)
class Target:
    """A resolved destination, ready to send to. `label` is safe to log; `value` is not."""

    kind: str
    value: str
    label: str


def resolve(destinations: list[Destination]) -> tuple[list[Target], list[str]]:
    """Returns (targets, names of secrets that are not set)."""
    targets, missing = [], []
    for d in destinations:
        value = resolve_secret(d.secret)
        if value:
            targets.append(Target(d.kind, value, f"{d.kind}:{d.secret}"))
        else:
            missing.append(d.secret)
    return targets, missing


# --- rendering ---

def subject(topic_name: str, today: date | None = None) -> str:
    today = today or date.today()
    return f"Daily Digest: {topic_name} · {today.strftime('%d %b %Y')}"


def email_html(topic_name: str, digest: str, articles: list[Article], today: date | None = None) -> str:
    items = "".join(
        f'<p style="margin:0 0 14px;line-height:1.5">{item}</p>'
        for item in summarize.render_html_items(digest, articles)
    )
    return (
        '<div style="font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;max-width:640px;'
        'color:#1f2328;font-size:15px">'
        f'<h2 style="margin:0 0 4px;font-size:20px">Daily Digest: {html.escape(topic_name)}</h2>'
        f'<p style="margin:0 0 18px;color:#656d76">{(today or date.today()).strftime("%A, %d %B %Y")}</p>'
        f"{items}"
        '<p style="margin:24px 0 0;color:#656d76;font-size:12px">Researched and written by the Daily '
        'News Digest agent. Every story links to its source.</p></div>'
    )


def telegram_chunks(topic_name: str, digest: str, articles: list[Article]) -> list[str]:
    """Splits the digest at story boundaries so each message fits Telegram's limit."""
    header = f"<b>📰 Daily Digest: {html.escape(topic_name)}</b>"
    chunks, current = [], header
    for item in summarize.render_html_items(digest, articles):
        if len(item) > TELEGRAM_LIMIT:  # one huge story: shorten its text, keep it whole HTML
            item = item[: TELEGRAM_LIMIT - 1].rsplit(" <a ", 1)[0] + "…"
        if len(current) + 2 + len(item) > TELEGRAM_LIMIT:
            chunks.append(current)
            current = item
        else:
            current += "\n\n" + item
    chunks.append(current)
    return chunks


# --- senders ---

def send_telegram(chat_id: str, messages: list[str], attempts: int = 3, sleep=time.sleep) -> None:
    token = resolve_secret("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    url = f"{TELEGRAM_API}/bot{token}/sendMessage"
    for text in messages:
        error = ""
        for attempt in range(1, attempts + 1):
            try:
                res = requests.post(
                    url,
                    json={"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                          "disable_web_page_preview": True},
                    timeout=15,
                )
                if res.ok:
                    break
                body = res.json() if "json" in res.headers.get("content-type", "") else {}
                # Never include the URL in errors: it contains the bot token
                error = f"HTTP {res.status_code}: {body.get('description', res.text[:200])}"
                if res.status_code == 429:
                    sleep(float(body.get("parameters", {}).get("retry_after", 2 ** attempt)))
                    continue
                if res.status_code < 500:
                    raise RuntimeError(f"Telegram send failed: {error}")
            except requests.RequestException as e:
                error = type(e).__name__
            if attempt < attempts:
                sleep(2 ** attempt)
        else:
            raise RuntimeError(f"Telegram send failed after {attempts} attempts: {error}")


def send_email(recipients: str, subject_line: str, text: str, html_body: str) -> None:
    user = resolve_secret("SMTP_USER")
    password = resolve_secret("SMTP_PASSWORD")
    if not user or not password:
        raise RuntimeError("SMTP_USER and SMTP_PASSWORD must be set to send email")
    host = resolve_secret("SMTP_HOST") or "smtp.gmail.com"
    port = int(resolve_secret("SMTP_PORT") or 465)
    to = [a.strip() for a in recipients.replace(";", ",").split(",") if a.strip()]
    if not to:
        raise RuntimeError("email secret contains no addresses")

    msg = EmailMessage()
    msg["Subject"] = subject_line
    msg["From"] = resolve_secret("EMAIL_FROM") or user
    msg["To"] = msg["From"]  # recipients go in Bcc so users never see each other's addresses
    msg["Bcc"] = ", ".join(to)
    msg.set_content(text)
    msg.add_alternative(html_body, subtype="html")

    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=context, timeout=30) as server:
            server.login(user, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as server:
            server.starttls(context=context)
            server.login(user, password)
            server.send_message(msg)


def send(target: Target, topic_name: str, digest: str, articles: list[Article]) -> None:
    if target.kind == "slack":
        header = f"*Daily Digest: {summarize.slack_escape(topic_name)}*"
        slack.post(target.value, f"{header}\n\n{summarize.render(digest, articles, slack=True)}")
    elif target.kind == "telegram":
        send_telegram(target.value, telegram_chunks(topic_name, digest, articles))
    elif target.kind == "email":
        text = f"Daily Digest: {topic_name}\n\n{summarize.render(digest, articles, slack=False)}"
        send_email(target.value, subject(topic_name), text, email_html(topic_name, digest, articles))
    else:
        raise ValueError(f"Unknown destination kind {target.kind}")


def send_alert(target: Target, text: str) -> None:
    """Best-effort plain alert (failures, tests). Raises on failure; callers decide."""
    if target.kind == "slack":
        slack.post(target.value, summarize.slack_escape(text), attempts=1)
    elif target.kind == "telegram":
        send_telegram(target.value, [html.escape(text)], attempts=1)
    elif target.kind == "email":
        send_email(target.value, text.split("\n", 1)[0][:120], text, f"<p>{html.escape(text)}</p>")


def telegram_chat_ids() -> list[tuple[str, str]]:
    """Chats that recently messaged the bot: (chat id, name). Used for setup."""
    token = resolve_secret("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN first (create a bot with @BotFather).")
    res = requests.get(f"{TELEGRAM_API}/bot{token}/getUpdates", timeout=15)
    if not res.ok:
        raise SystemExit(f"Telegram error: HTTP {res.status_code}")
    chats = {}
    for update in res.json().get("result", []):
        message = update.get("message") or update.get("channel_post") or update.get("my_chat_member") or {}
        chat = message.get("chat") or {}
        if "id" in chat:
            name = chat.get("title") or " ".join(filter(None, [chat.get("first_name"), chat.get("last_name")]))
            chats[str(chat["id"])] = name or chat.get("username", "")
    return list(chats.items())
