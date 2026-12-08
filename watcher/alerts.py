"""Alert model and rendering for each delivery channel."""
import html
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

SECTIONS = [
    ("etf", "📊 ETF Flows"),
    ("whale", "🐋 Whale Transfers"),
    ("corp", "🏢 Corporate Treasury Moves"),
    ("health", "⚠️ Data source problems"),
]


@dataclass
class Alert:
    key: str
    section: str          # etf | whale | corp | health
    title: str
    lines: list = field(default_factory=list)   # each item: [text, url or ""]

    def to_dict(self):
        return {"key": self.key, "section": self.section, "title": self.title, "lines": self.lines}

    @staticmethod
    def from_dict(d):
        return Alert(d["key"], d["section"], d["title"], d.get("lines", []))


def btc(x, dp=None):
    dp = dp if dp is not None else (0 if abs(x) >= 100 else 2)
    return f"{x:,.{dp}f}"


def usd(x):
    a = abs(x)
    s = f"US${a/1e9:,.2f}B" if a >= 1e9 else f"US${a/1e6:,.1f}M" if a >= 1e6 else f"US${a:,.0f}"
    return ("-" if x < 0 else "") + s


def signed(x, fmt):
    return ("+" if x > 0 else "") + fmt(x)


def short(addr):
    return addr if len(addr) <= 14 else f"{addr[:6]}...{addr[-4:]}"


def _line(channel, text, url):
    if channel == "telegram":
        t = html.escape(text)
        return f'• <a href="{html.escape(url, quote=True)}">{t}</a>' if url else f"• {t}"
    if channel == "slack":
        t = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return f"• <{url}|{t}>" if url else f"• {t}"
    if channel == "discord":
        t = text.replace("[", "(").replace("]", ")")
        return f"- [{t}](<{url}>)" if url else f"- {t}"
    return f"- {text}" + (f"\n  {url}" if url else "")


def _bold(channel, text):
    if channel == "telegram":
        return f"<b>{html.escape(text)}</b>"
    if channel == "slack":
        return f"*{text}*"
    if channel == "discord":
        return f"**{text}**"
    return text


def render(alerts, channel, tz="Australia/Sydney"):
    """Return the digest text for one channel."""
    now = datetime.now(ZoneInfo(tz)).strftime("%a %d %b, %I:%M %p").replace(" 0", " ")
    out = [_bold(channel, f"BTC Flow Watch · {now}")]
    for sec, heading in SECTIONS:
        items = [a for a in alerts if a.section == sec]
        if not items:
            continue
        out.append("")
        out.append(_bold(channel, heading))
        for a in items:
            out.append(_bold(channel, a.title) if channel != "email" else a.title)
            for text, url in a.lines:
                out.append(_line(channel, text, url))
    return "\n".join(out)


def chunk(text, limit):
    """Split on line breaks so no message exceeds the channel's size limit."""
    parts, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            parts.append(cur) if cur else None
            cur = ""
            parts.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            parts.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        parts.append(cur)
    return parts
