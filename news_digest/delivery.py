"""Delivers a digest by email or Slack.

Configs name *secrets*, never raw addresses (the repo is public):

    deliver:
      - slack: SLACK_WEBHOOK_URL_PRADIP        # secret = Slack incoming-webhook URL
      - email: PRADIP_EMAIL                    # secret = one or more addresses, comma-separated

Shared sender settings, set once as secrets:
    email:    SMTP_USER, SMTP_PASSWORD (e.g. a Gmail app password), optional SMTP_HOST
              (default smtp.gmail.com), SMTP_PORT (465 = SSL, 587 = STARTTLS), EMAIL_FROM
"""

import html
import smtplib
import ssl
from dataclasses import dataclass
from datetime import date
from email.message import EmailMessage

from . import slack, summarize
from .models import Article, Destination
from .user_config import resolve_secret

KINDS = ("slack", "email")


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
        "News Digest agent. Every story links to its source.</p></div>"
    )


# --- senders ---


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
        header = f"📰 *Daily Digest: {summarize.slack_escape(topic_name)}* · {date.today().strftime('%a %d %b %Y')}"
        slack.post(target.value, f"{header}\n\n{summarize.render(digest, articles, slack=True)}")
    elif target.kind == "email":
        text = f"Daily Digest: {topic_name}\n\n{summarize.render(digest, articles, slack=False)}"
        send_email(target.value, subject(topic_name), text, email_html(topic_name, digest, articles))
    else:
        raise ValueError(f"Unknown destination kind {target.kind}")


def send_alert(target: Target, text: str) -> None:
    """Best-effort plain alert (failures, tests). Raises on failure; callers decide."""
    if target.kind == "slack":
        slack.post(target.value, summarize.slack_escape(text), attempts=1)
    elif target.kind == "email":
        send_email(target.value, text.split("\n", 1)[0][:120], text, f"<p>{html.escape(text)}</p>")
