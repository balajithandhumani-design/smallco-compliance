from datetime import date, datetime, timezone

from smallco_compliance import Calendar, CompanyProfile
from smallco_compliance.ics import _fold, to_ics


def test_ics_structure():
    p = CompanyProfile.load("examples/opc_qrmp.toml")
    dls = Calendar(p).upcoming(date(2026, 11, 29), 60)
    text = to_ics(p, dls, (7, 1), now=datetime(2026, 11, 29, tzinfo=timezone.utc))
    assert text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n")
    assert text.count("BEGIN:VEVENT") == len(dls)
    assert text.count("BEGIN:VALARM") == 2 * len(dls)
    assert "DTSTART;VALUE=DATE:20261129" in text
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))


def test_uids_stable():
    p = CompanyProfile.load("examples/opc_qrmp.toml")
    dls = Calendar(p).upcoming(date(2026, 11, 29), 60)
    a = to_ics(p, dls, now=datetime(2026, 1, 1, tzinfo=timezone.utc))
    b = to_ics(p, dls, now=datetime(2026, 1, 2, tzinfo=timezone.utc))
    uid = lambda t: [l for l in t.split("\r\n") if l.startswith("UID:")]
    assert uid(a) == uid(b)


def test_fold_unicode():
    line = "DESCRIPTION:" + "₹" * 60
    parts = _fold(line)
    assert all(len(p.encode()) <= 75 for p in parts)
    assert "".join(p[1:] if i else p for i, p in enumerate(parts)) == line
