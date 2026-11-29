from datetime import date

from smallco_compliance import Calendar


def due(profile, rule_id, start=date(2026, 4, 1), end=date(2027, 3, 31)):
    return [d.due_date for d in Calendar(profile).deadlines(start, end) if d.rule.id == rule_id]


def forms(profile, start=date(2026, 4, 1), end=date(2027, 3, 31)):
    return {d.rule.id for d in Calendar(profile).deadlines(start, end)}


# ---- MCA -------------------------------------------------------------------

def test_opc_aoc4_is_180_days_from_fy_end(profile_factory):
    p = profile_factory(entity_type="opc")
    assert due(p, "aoc-4-opc") == [date(2026, 9, 27)]
    assert due(p, "mgt-7a-opc") == [date(2026, 11, 29)]
    ids = forms(p)
    assert "aoc-4" not in ids and "mgt-7" not in ids and "agm" not in ids


def test_pvt_ltd_uses_agm_date_when_given(profile_factory):
    p = profile_factory(agm_dates={"2025-26": "2026-09-10"})
    assert due(p, "aoc-4") == [date(2026, 10, 10)]
    assert due(p, "mgt-7a") == [date(2026, 11, 9)]


def test_agm_deadline_dropped_once_agm_held(profile_factory):
    p = profile_factory(agm_dates={"2025-26": "2026-09-10"})
    assert due(p, "agm") == []
    assert due(profile_factory(), "agm") == [date(2026, 9, 30)]


def test_pvt_ltd_assumes_last_agm_date(profile_factory):
    p = profile_factory()
    assert due(p, "agm") == [date(2026, 9, 30)]
    assert due(p, "aoc-4") == [date(2026, 10, 30)]
    dl = [d for d in Calendar(p).deadlines(date(2026, 4, 1), date(2027, 3, 31)) if d.rule.id == "aoc-4"][0]
    assert "assumed" in dl.assumption


def test_non_small_company_files_mgt7(profile_factory):
    p = profile_factory(turnover_inr=200_00_00_000)
    ids = forms(p)
    assert "mgt-7" in ids and "mgt-7a" not in ids


def test_first_agm_within_nine_months(profile_factory):
    p = profile_factory(incorporation_date=date(2025, 2, 10))  # first FY ends 31 Mar 2026
    assert due(p, "agm") == [date(2026, 12, 31)]
    assert due(p, "inc-20a", date(2025, 1, 1)) == [date(2025, 8, 9)]


def test_conditional_mca_forms(profile_factory):
    p = profile_factory()
    assert not {"dpt-3", "msme-1", "adt-1"} & forms(p)
    p = profile_factory(has_loans_or_deposits=True, has_msme_dues=True, auditor_appointed_at_next_agm=True)
    assert due(p, "dpt-3") == [date(2026, 6, 30)]
    assert due(p, "msme-1") == [date(2026, 4, 30), date(2026, 10, 31)]
    assert due(p, "adt-1") == [date(2026, 10, 15)]


def test_dir3_kyc_triennial(profile_factory):
    p = profile_factory(dir3_kyc_last_fy="2025-26")
    assert due(p, "dir-3-kyc", date(2026, 1, 1), date(2032, 12, 31)) == [date(2028, 6, 30), date(2031, 6, 30)]


def test_llp_forms(profile_factory):
    p = profile_factory(entity_type="llp")
    assert due(p, "llp-form-11") == [date(2026, 5, 30)]
    assert due(p, "llp-form-8") == [date(2026, 10, 30)]
    assert not {"aoc-4", "mgt-7", "mgt-7a", "dpt-3", "inc-20a"} & forms(p)


# ---- GST -------------------------------------------------------------------

def test_unregistered_has_no_gst(profile_factory):
    p = profile_factory()
    assert not any(d.rule.authority == "GST" for d in Calendar(p).deadlines(date(2026, 4, 1), date(2027, 3, 31)))


def test_regular_monthly(profile_factory):
    p = profile_factory(gst={"registered": True, "scheme": "regular", "state": "Karnataka"})
    assert due(p, "gstr-1-monthly", date(2026, 12, 1), date(2027, 1, 31)) == [date(2026, 12, 11), date(2027, 1, 11)]
    assert due(p, "gstr-3b-monthly", date(2026, 12, 1), date(2026, 12, 31)) == [date(2026, 12, 20)]
    assert "cmp-08" not in forms(p)


def test_qrmp_state_dates(profile_factory):
    x = profile_factory(gst={"registered": True, "scheme": "qrmp", "state": "Maharashtra"})
    y = profile_factory(gst={"registered": True, "scheme": "qrmp", "state": "Delhi"})
    assert due(x, "gstr-3b-qrmp", date(2027, 1, 1), date(2027, 1, 31)) == [date(2027, 1, 22)]
    assert due(y, "gstr-3b-qrmp", date(2027, 1, 1), date(2027, 1, 31)) == [date(2027, 1, 24)]
    assert due(x, "gstr-1-qrmp", date(2027, 1, 1), date(2027, 1, 31)) == [date(2027, 1, 13)]


def test_qrmp_pmt06_only_first_two_months_of_quarter(profile_factory):
    p = profile_factory(gst={"registered": True, "scheme": "qrmp", "state": "Delhi"})
    # Oct, Nov payments due 25 Nov, 25 Dec; Dec is covered by the quarterly 3B.
    assert due(p, "pmt-06", date(2026, 11, 1), date(2027, 1, 31)) == [date(2026, 11, 25), date(2026, 12, 25)]


def test_composition(profile_factory):
    p = profile_factory(gst={"registered": True, "scheme": "composition", "state": "Delhi"})
    assert due(p, "cmp-08") == [date(2026, 4, 18), date(2026, 7, 18), date(2026, 10, 18), date(2027, 1, 18)]
    assert due(p, "gstr-4") == [date(2026, 6, 30)]
    assert not {"gstr-9", "gstr-1-monthly", "gstr-3b-monthly"} & forms(p)


def test_gstr9_optional_below_two_crore_and_9c_above_five(profile_factory):
    small = profile_factory(turnover_inr=1_50_00_000, gst={"registered": True, "scheme": "regular"})
    big = profile_factory(turnover_inr=6_00_00_000, gst={"registered": True, "scheme": "regular"})
    s9 = [d for d in Calendar(small).deadlines(date(2026, 4, 1), date(2027, 3, 31)) if d.rule.id == "gstr-9"]
    b9 = [d for d in Calendar(big).deadlines(date(2026, 4, 1), date(2027, 3, 31)) if d.rule.id == "gstr-9"]
    assert s9[0].optional and not b9[0].optional
    assert s9[0].due_date == date(2026, 12, 31)
    assert "gstr-9c" in forms(big) and "gstr-9c" not in forms(small)


def test_gst_starts_at_registration(profile_factory):
    p = profile_factory(gst={"registered": True, "scheme": "regular", "registration_date": "2026-09-15"})
    assert due(p, "gstr-1-monthly", date(2026, 4, 1), date(2026, 11, 30)) == [date(2026, 10, 11), date(2026, 11, 11)]
    assert due(p, "gstr-9", date(2026, 4, 1), date(2026, 12, 31)) == []  # FY 2025-26 predates registration


def test_results_sorted(profile_factory):
    p = profile_factory(gst={"registered": True, "scheme": "regular"})
    dates = [d.due_date for d in Calendar(p).deadlines(date(2026, 4, 1), date(2027, 3, 31))]
    assert dates == sorted(dates)
