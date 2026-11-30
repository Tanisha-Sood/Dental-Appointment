"""Small shared helpers: message sanitising, date parsing/formatting, name normalising."""
import re
from datetime import date, datetime
from typing import List

from dateutil import parser as date_parser
from langchain_core.messages import BaseMessage


# ── LLM message helpers ───────────────────────────────────────────────────────
def sanitize_messages(messages: List[BaseMessage]) -> List[BaseMessage]:
    """LLM APIs reject messages with empty content. Replace empty content with a space."""
    result = []
    for msg in messages:
        content = msg.content
        if content is None or content == "" or content == []:
            msg = msg.model_copy(update={"content": " "})
        result.append(msg)
    return result


def content_to_text(content) -> str:
    """Gemini may return content as a string OR a list of parts; always give back text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    parts = []
    for part in content:
        if isinstance(part, str):
            parts.append(part)
        elif isinstance(part, dict) and part.get("type", "text") == "text":
            parts.append(part.get("text", ""))
    return "".join(parts)


# ── Dates ─────────────────────────────────────────────────────────────────────
def now() -> datetime:
    return datetime.now().replace(microsecond=0)


def parse_slot(value) -> datetime:
    """Parse '5/10/2026 9:00' (M/D/YYYY) or ISO strings into a datetime."""
    if isinstance(value, datetime):
        return value.replace(second=0, microsecond=0)
    try:
        return date_parser.parse(str(value).strip(), dayfirst=False).replace(second=0, microsecond=0)
    except (ValueError, OverflowError, TypeError):
        raise ValueError(f"Invalid date/time '{value}'. Use M/D/YYYY H:MM, e.g. 5/10/2026 9:00")


def parse_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return parse_slot(value).date()


def fmt_slot(dt) -> str:
    """Platform independent 'M/D/YYYY H:MM' (strftime's %-m breaks on Windows)."""
    return f"{dt.month}/{dt.day}/{dt.year} {dt.hour}:{dt.minute:02d}"


def fmt_time12(dt) -> str:
    """4:30 PM"""
    return f"{dt.hour % 12 or 12}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'}"


def fmt_nice(dt) -> str:
    """'Tue, 2 Dec 2026 at 4:30 PM' - what patients should see."""
    return f"{dt:%a}, {dt.day} {dt:%b %Y} at {fmt_time12(dt)}"


def hhmm_to_12h(hhmm: str) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def fmt_date(d) -> str:
    return f"{d.month}/{d.day}/{d.year}"


# ── Names ─────────────────────────────────────────────────────────────────────
def norm_name(value) -> str:
    """'Dr.  Emily Johnson ' -> 'emily johnson'."""
    text = re.sub(r"^\s*dr\.?\s+", "", str(value).strip(), flags=re.I)
    return re.sub(r"\s+", " ", text).lower()


def title_name(value: str) -> str:
    return "Dr. " + " ".join(w.capitalize() for w in value.split())
