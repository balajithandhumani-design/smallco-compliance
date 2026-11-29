"""Delivery channels for reminders. Credentials come from environment variables, never the profile.

| channel  | environment variables |
|----------|-----------------------|
| stdout   | none |
| email    | SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM, REMINDER_EMAIL_TO* |
| webhook  | WEBHOOK_URL (Slack, Discord, Google Chat, Zapier, n8n, ...) |
| whatsapp | WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_TO*, WHATSAPP_TEMPLATE (optional),
|          | WHATSAPP_TEMPLATE_LANG (default en) |

* recipients can also be set in the profile under [reminders].
"""

from __future__ import annotations

import json
import os
import smtplib
import sys
import urllib.request
from email.message import EmailMessage
from typing import Callable, Mapping

from .remind import Digest

WHATSAPP_API = "https://graph.facebook.com/v21.0/{phone_id}/messages"
WHATSAPP_MAX_PARAM = 1000

Poster = Callable[[str, dict, dict], None]


class ChannelError(RuntimeError):
    pass


def _env(env: Mapping[str, str], key: str, default: str | None = None) -> str:
    value = env.get(key, default)
    if not value:
        raise ChannelError(f"environment variable {key} is not set")
    return value


def _split(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def http_post_json(url: str, payload: dict, headers: dict) -> None:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - URL comes from the operator
        if resp.status >= 300:
            raise ChannelError(f"POST {url} returned HTTP {resp.status}")


def send_stdout(digest: Digest, env: Mapping[str, str] = os.environ, **_) -> None:
    print(digest.text())


def send_email(digest: Digest, env: Mapping[str, str] = os.environ, smtp_factory=None, **_) -> None:
    to = list(digest.profile.reminders.email_to) or _split(env.get("REMINDER_EMAIL_TO"))
    if not to:
        raise ChannelError("no email recipients: set reminders.email_to in the profile or REMINDER_EMAIL_TO")
    host = _env(env, "SMTP_HOST")
    port = int(env.get("SMTP_PORT", "587"))
    msg = EmailMessage()
    msg["Subject"] = digest.subject
    msg["From"] = _env(env, "SMTP_FROM", env.get("SMTP_USER"))
    msg["To"] = ", ".join(to)
    msg.set_content(digest.text())
    if smtp_factory is None:
        smtp_factory = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
    with smtp_factory(host, port, timeout=30) as smtp:
        if port != 465 and hasattr(smtp, "starttls"):
            smtp.starttls()
        if env.get("SMTP_USER"):
            smtp.login(env["SMTP_USER"], _env(env, "SMTP_PASSWORD"))
        smtp.send_message(msg)


def send_webhook(digest: Digest, env: Mapping[str, str] = os.environ, post: Poster = http_post_json, **_) -> None:
    text = digest.text()
    # "text" is read by Slack and Google Chat, "content" by Discord; the rest is for automation tools.
    payload = {"text": text, "content": text[:2000], **digest.to_dict()}
    post(_env(env, "WEBHOOK_URL"), payload, {})


def send_whatsapp(digest: Digest, env: Mapping[str, str] = os.environ, post: Poster = http_post_json, **_) -> None:
    """WhatsApp Business Cloud API.

    WhatsApp only delivers free-form text inside a 24-hour window after the recipient last messaged
    you. For scheduled reminders, create and get approved a message template with one body
    variable ({{1}}) and set WHATSAPP_TEMPLATE to its name; the digest is passed as that variable.
    """
    token = _env(env, "WHATSAPP_TOKEN")
    url = WHATSAPP_API.format(phone_id=_env(env, "WHATSAPP_PHONE_NUMBER_ID"))
    to = list(digest.profile.reminders.whatsapp_to) or _split(env.get("WHATSAPP_TO"))
    if not to:
        raise ChannelError("no WhatsApp recipients: set reminders.whatsapp_to in the profile or WHATSAPP_TO")
    template = env.get("WHATSAPP_TEMPLATE")
    text = digest.text()
    for number in to:
        if template:
            # Template variables cannot contain newlines or long runs of spaces.
            param = " | ".join(line for line in text.splitlines() if line.strip())[:WHATSAPP_MAX_PARAM]
            payload = {
                "messaging_product": "whatsapp", "to": number, "type": "template",
                "template": {
                    "name": template,
                    "language": {"code": env.get("WHATSAPP_TEMPLATE_LANG", "en")},
                    "components": [{"type": "body", "parameters": [{"type": "text", "text": param}]}],
                },
            }
        else:
            payload = {"messaging_product": "whatsapp", "to": number, "type": "text",
                       "text": {"body": text[:4096], "preview_url": False}}
        post(url, payload, {"Authorization": f"Bearer {token}"})


CHANNELS: dict[str, Callable[..., None]] = {
    "stdout": send_stdout,
    "email": send_email,
    "webhook": send_webhook,
    "whatsapp": send_whatsapp,
}


def deliver(digest: Digest, channels: list[str], env: Mapping[str, str] = os.environ, **kw) -> list[str]:
    """Send to each channel. Returns a list of error messages (empty when all succeeded)."""
    errors = []
    for name in channels:
        try:
            CHANNELS[name](digest, env=env, **kw)
        except Exception as exc:  # one broken channel should not stop the others
            errors.append(f"{name}: {exc}")
            print(f"reminder channel {name} failed: {exc}", file=sys.stderr)
    return errors
