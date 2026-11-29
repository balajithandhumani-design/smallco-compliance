from datetime import date, timedelta

from smallco_compliance import Calendar, RuleSet
from smallco_compliance.penalties import estimate, penalty_rule


def _dl(profile, rule_id, start=date(2026, 4, 1), end=date(2027, 3, 31)):
    return [d for d in Calendar(profile).deadlines(start, end) if d.rule.id == rule_id][0]


def test_every_rule_has_penalty_data():
    missing = [r.id for r in RuleSet.bundled().rules if penalty_rule(r.id) is None]
    assert missing == []


def test_not_late_returns_none(profile_factory):
    p = profile_factory(entity_type="opc")
    d = _dl(p, "aoc-4-opc")
    assert estimate(d, p, d.due_date) is None


def test_mca_per_day_uncapped(profile_factory):
    p = profile_factory(entity_type="opc")
    d = _dl(p, "aoc-4-opc")  # due 27 Sep 2026
    fee = estimate(d, p, date(2026, 12, 6))
    assert fee.days_late == 70 and fee.amount == 7000


def test_gst_cap_by_turnover(profile_factory):
    small = profile_factory(turnover_inr=1_00_00_000, gst={"registered": True, "scheme": "regular"})
    mid = profile_factory(turnover_inr=3_00_00_000, gst={"registered": True, "scheme": "regular"})
    d = _dl(small, "gstr-3b-monthly")
    assert estimate(d, small, d.due_date + timedelta(days=10)).amount == 500
    assert estimate(d, small, date(2027, 3, 1)).amount == 2000
    d = _dl(mid, "gstr-3b-monthly")
    assert estimate(d, mid, date(2027, 3, 1)).amount == 5000
    assert "interest" in estimate(d, mid, date(2027, 3, 1)).interest.lower()


def test_gstr9_percentage_cap(profile_factory):
    p = profile_factory(turnover_inr=3_00_00_000, gst={"registered": True, "scheme": "regular"})
    d = _dl(p, "gstr-9")  # due 31 Dec 2026
    fee = estimate(d, p, date(2027, 12, 31))
    assert fee.amount == 12000  # 0.04% of Rs 3 crore caps Rs 100/day x 365


def test_mca_slab(profile_factory):
    p = profile_factory(paid_up_capital_inr=100000, has_loans_or_deposits=True)
    d = _dl(p, "dpt-3")  # 30 Jun 2026
    assert estimate(d, p, date(2026, 7, 20)).amount == 400    # 2 x Rs 200
    assert estimate(d, p, date(2027, 6, 30)).amount == 2400   # 12 x Rs 200


def test_flat_and_none(profile_factory):
    p = profile_factory(gst={"registered": True, "scheme": "qrmp", "state": "Delhi"})
    d = _dl(p, "pmt-06")
    fee = estimate(d, p, date(2027, 3, 31))
    assert fee.amount is None and "18%" in fee.interest
    p = profile_factory(dir3_kyc_last_fy="2022-23")
    d = _dl(p, "dir-3-kyc", date(2025, 4, 1), date(2026, 12, 31))
    assert estimate(d, p, date(2026, 12, 31)).amount == 5000
