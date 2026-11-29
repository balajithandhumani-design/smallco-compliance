from datetime import date

from smallco_compliance import Calendar
from smallco_compliance.status import FilingStatus, default_status_path


def test_default_path():
    assert str(default_status_path("x/company.toml")).endswith("x/company.status.json")


def test_mark_save_load_unmark(tmp_path, profile_factory):
    path = tmp_path / "s.json"
    st = FilingStatus.load(path)
    st.mark("aoc-4", "FY 2025-26", date(2026, 10, 1), "SRN1")
    st.save()
    st2 = FilingStatus.load(path)
    p = profile_factory()
    dl = [d for d in Calendar(p).deadlines(date(2026, 4, 1), date(2027, 3, 31)) if d.rule.id == "aoc-4"][0]
    assert st2.is_filed(dl)
    assert st2.filed_on(dl) == date(2026, 10, 1)
    assert st2.records["aoc-4"]["FY 2025-26"]["reference"] == "SRN1"
    assert st2.unmark("aoc-4", "FY 2025-26")
    assert not st2.unmark("aoc-4", "FY 2025-26")
    assert st2.records == {}
