from datetime import date

from smallco_compliance.fy import FinancialYear, add_months


def test_containing():
    assert FinancialYear.containing(date(2026, 3, 31)).label == "2025-26"
    assert FinancialYear.containing(date(2026, 4, 1)).label == "2026-27"


def test_first_fy_before_january():
    fy = FinancialYear.first_for(date(2024, 6, 15))
    assert fy.start == date(2024, 6, 15)
    assert fy.end == date(2025, 3, 31)


def test_first_fy_incorporated_jan_to_mar_runs_to_next_march():
    fy = FinancialYear.first_for(date(2025, 2, 10))
    assert fy.end == date(2026, 3, 31)
    assert fy.label == "2025-26"


def test_add_months_clamps_and_last():
    assert add_months(date(2026, 3, 31), 1, 31) == date(2026, 4, 30)
    assert add_months(date(2026, 3, 31), 6, "last") == date(2026, 9, 30)
    assert add_months(date(2026, 12, 31), 2, "last") == date(2027, 2, 28)
