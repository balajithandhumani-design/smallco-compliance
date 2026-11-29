from datetime import date

from smallco_compliance import CompanyProfile
from smallco_compliance.notify import ChannelError, deliver, send_email, send_webhook, send_whatsapp
from smallco_compliance.remind import build_digest, overdue
from smallco_compliance.status import FilingStatus


def opc(**kw):
    base = dict(
        name="Test OPC", entity_type="opc", incorporation_date="2024-06-15", turnover_inr=4500000,
        dir3_kyc_last_fy="2025-26", tracking_since="2026-09-01",
        gst={"registered": True, "scheme": "qrmp", "state": "Tamil Nadu"},
    )
    base.update(kw)
    return CompanyProfile.from_dict(base)


def test_due_soon_only_on_reminder_days():
    p = opc()
    d = build_digest(p, FilingStatus(), date(2026, 11, 22))  # MGT-7A OPC due 29 Nov = 7 days
    assert "mgt-7a-opc" in {x.rule.id for x in d.due_soon}
    d = build_digest(p, FilingStatus(), date(2026, 11, 21))  # 8 days: no reminder
    assert "mgt-7a-opc" not in {x.rule.id for x in d.due_soon}


def test_optional_excluded_by_default():
    p = opc()
    d = build_digest(p, FilingStatus(), date(2026, 12, 6))  # IFF due 13 Dec
    assert "iff" not in {x.rule.id for x in d.due_soon}
    p = opc(reminders={"include_optional": True})
    d = build_digest(p, FilingStatus(), date(2026, 12, 6))
    assert "iff" in {x.rule.id for x in d.due_soon}


def test_filed_items_are_not_reminded():
    p = opc()
    st = FilingStatus()
    st.mark("mgt-7a-opc", "FY 2025-26", date(2026, 11, 1))
    d = build_digest(p, st, date(2026, 11, 22))
    assert "mgt-7a-opc" not in {x.rule.id for x in d.due_soon}


def test_overdue_respects_tracking_since_and_repeat():
    p = opc()
    items = overdue(p, FilingStatus(), date(2026, 11, 22))
    ids = {d.rule.id for d, _ in items}
    assert "aoc-4-opc" in ids                       # 27 Sep 2026
    assert all(d.due_date >= date(2026, 9, 1) for d, _ in items)
    # AOC-4 is 56 days late on 22 Nov (a multiple of 7) but 57 on 23 Nov.
    assert "aoc-4-opc" in {d.rule.id for d, _ in build_digest(p, FilingStatus(), date(2026, 11, 22)).overdue}
    assert "aoc-4-opc" not in {d.rule.id for d, _ in build_digest(p, FilingStatus(), date(2026, 11, 23)).overdue}
    assert "aoc-4-opc" in {d.rule.id for d, _ in build_digest(p, FilingStatus(), date(2026, 11, 23), all_overdue=True).overdue}


def test_digest_text_mentions_late_fee():
    text = build_digest(opc(), FilingStatus(), date(2026, 11, 22)).text()
    assert "OVERDUE" in text and "Rs 5,600" in text and "DUE SOON" in text


def test_webhook_payload():
    calls = []
    digest = build_digest(opc(), FilingStatus(), date(2026, 11, 22))
    send_webhook(digest, env={"WEBHOOK_URL": "https://hooks.example/x"}, post=lambda *a: calls.append(a))
    url, payload, _ = calls[0]
    assert url == "https://hooks.example/x"
    assert payload["text"] == digest.text() and payload["due_soon"]


def test_whatsapp_template_and_text():
    calls = []
    digest = build_digest(opc(), FilingStatus(), date(2026, 11, 22))
    env = {"WHATSAPP_TOKEN": "t", "WHATSAPP_PHONE_NUMBER_ID": "123", "WHATSAPP_TO": "911,912",
           "WHATSAPP_TEMPLATE": "compliance_digest"}
    send_whatsapp(digest, env=env, post=lambda *a: calls.append(a))
    assert len(calls) == 2
    url, payload, headers = calls[0]
    assert url.endswith("/123/messages") and headers["Authorization"] == "Bearer t"
    param = payload["template"]["components"][0]["parameters"][0]["text"]
    assert "\n" not in param and len(param) <= 1000
    calls.clear()
    send_whatsapp(digest, env={**env, "WHATSAPP_TEMPLATE": ""}, post=lambda *a: calls.append(a))
    assert calls[0][1]["type"] == "text"


def test_email_uses_smtp():
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent["host"] = (host, port)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            pass
        def starttls(self):
            sent["tls"] = True
        def login(self, u, p):
            sent["login"] = u
        def send_message(self, msg):
            sent["msg"] = msg

    digest = build_digest(opc(reminders={"email_to": "a@example.com"}), FilingStatus(), date(2026, 11, 22))
    env = {"SMTP_HOST": "smtp.example.com", "SMTP_USER": "u@example.com", "SMTP_PASSWORD": "p"}
    send_email(digest, env=env, smtp_factory=FakeSMTP)
    assert sent["host"] == ("smtp.example.com", 587) and sent["tls"] and sent["login"] == "u@example.com"
    assert sent["msg"]["To"] == "a@example.com" and "due soon" in sent["msg"]["Subject"]


def test_missing_config_is_reported_not_raised():
    digest = build_digest(opc(), FilingStatus(), date(2026, 11, 22))
    errors = deliver(digest, ["webhook", "email"], env={})
    assert len(errors) == 2 and "WEBHOOK_URL" in errors[0]
    try:
        send_webhook(digest, env={})
    except ChannelError:
        pass
    else:
        raise AssertionError("expected ChannelError")
