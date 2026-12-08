"""Delivery: Telegram, Discord, Slack and email. Sends to every channel that is configured."""
import logging
import smtplib
from email.mime.text import MIMEText

from .alerts import chunk, render

log = logging.getLogger(__name__)


def channels(cfg):
    out = []
    if cfg.telegram_token and cfg.telegram_chat_id:
        out.append("telegram")
    if cfg.discord_webhook:
        out.append("discord")
    if cfg.slack_webhook:
        out.append("slack")
    if cfg.smtp_host and cfg.email_to:
        out.append("email")
    return out


def deliver(cfg, http, alerts):
    """Returns True if at least one configured channel accepted the digest."""
    if not alerts:
        return True
    chans = channels(cfg)
    if cfg.dry_run or not chans:
        if not chans:
            log.warning("No delivery channel configured, printing instead")
        print(render(alerts, "discord", cfg.timezone))
        return True
    ok = False
    for ch in chans:
        try:
            text = render(alerts, ch, cfg.timezone)
            if ch == "telegram":
                for part in chunk(text, 3900):
                    http.post(f"https://api.telegram.org/bot{cfg.telegram_token}/sendMessage",
                              json={"chat_id": cfg.telegram_chat_id, "text": part,
                                    "parse_mode": "HTML", "disable_web_page_preview": True})
            elif ch == "discord":
                for part in chunk(text, 1900):
                    http.post(cfg.discord_webhook, json={"content": part, "flags": 4})
            elif ch == "slack":
                for part in chunk(text, 3500):
                    http.post(cfg.slack_webhook, json={"text": part})
            elif ch == "email":
                msg = MIMEText(text, "plain", "utf-8")
                msg["Subject"] = f"BTC Flow Watch: {len(alerts)} new alert{'s' if len(alerts) != 1 else ''}"
                msg["From"] = cfg.email_from or cfg.smtp_user
                msg["To"] = cfg.email_to
                if cfg.smtp_port == 465:
                    s = smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=30)
                else:
                    s = smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=30)
                    s.starttls()
                with s:
                    if cfg.smtp_user:
                        s.login(cfg.smtp_user, cfg.smtp_password)
                    s.sendmail(msg["From"], [x.strip() for x in cfg.email_to.split(",")], msg.as_string())
            ok = True
            log.info("Sent %d alert(s) via %s", len(alerts), ch)
        except Exception as e:  # noqa: BLE001
            log.error("Sending via %s failed: %s", ch, e)
    return ok
