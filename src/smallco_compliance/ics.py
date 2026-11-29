"""Export deadlines as an iCalendar (.ics) file that Google Calendar, Outlook and Apple Calendar import."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from .profile import CompanyProfile
from .schedule import Deadline

PRODID = "-//smallco-compliance//EN"


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    )


def _fold(line: str) -> list[str]:
    """RFC 5545: lines over 75 octets are folded with CRLF + space."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return [line]
    out, chunk = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(chunk) + len(b) > (75 if not out else 74):
            out.append(chunk.decode("utf-8"))
            chunk = b""
        chunk += b
    out.append(chunk.decode("utf-8"))
    return [out[0]] + [" " + c for c in out[1:]]


def uid_for(profile: CompanyProfile, d: Deadline) -> str:
    """Stable per company + rule + period, so re-importing updates events instead of duplicating."""
    key = f"{profile.name}|{d.rule.id}|{d.period}".encode("utf-8")
    return hashlib.sha1(key).hexdigest()[:20] + "@smallco-compliance"


def to_ics(
    profile: CompanyProfile,
    deadlines: list[Deadline],
    alarm_days: tuple[int, ...] = (7, 1),
    now: datetime | None = None,
) -> str:
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{_escape(profile.name + ' compliance')}",
    ]
    for d in deadlines:
        summary = f"{d.rule.form} due ({d.period})"
        if d.optional:
            summary += " [optional]"
        desc = [d.rule.title, f"Law: {d.rule.law}", "", d.rule.notes]
        if d.assumption:
            desc.append(f"Assumption: {d.assumption}")
        if d.rule.needs_verification:
            desc.append("This deadline is not fully certain. Check it before relying on it.")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid_for(profile, d)}",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{d.due_date:%Y%m%d}",
            f"DTEND;VALUE=DATE:{d.due_date + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{_escape(summary)}",
            f"DESCRIPTION:{_escape(chr(10).join(desc))}",
            f"CATEGORIES:{d.rule.authority}",
            "TRANSP:TRANSPARENT",
        ]
        for n in alarm_days:
            lines += [
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_escape(summary)}",
                f"TRIGGER:-P{n}D",
                "END:VALARM",
            ]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    folded = [part for line in lines for part in _fold(line)]
    return "\r\n".join(folded) + "\r\n"
