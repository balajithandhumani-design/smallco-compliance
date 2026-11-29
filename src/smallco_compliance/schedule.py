"""Turn rules + a profile into concrete dated deadlines."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterator

from .fy import FinancialYear, add_months, month_end
from .profile import CompanyProfile, EntityType
from .rules import Rule, RuleSet

# Directors who filed under the old annual regime in FY 2025-26 are next due in 2028.
DEFAULT_KYC_LAST_FY = 2025


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    label: str
    fy: FinancialYear


@dataclass(frozen=True)
class Deadline:
    rule: Rule
    due_date: date
    period: str
    optional: bool = False
    assumption: str = ""

    def days_left(self, today: date) -> int:
        return (self.due_date - today).days

    def to_dict(self, today: date | None = None) -> dict:
        d = {
            "rule_id": self.rule.id,
            "form": self.rule.form,
            "title": self.rule.title,
            "authority": self.rule.authority,
            "period": self.period,
            "due_date": self.due_date.isoformat(),
            "optional": self.optional,
            "needs_verification": self.rule.needs_verification,
            "law": self.rule.law,
            "notes": self.rule.notes,
        }
        if self.assumption:
            d["assumption"] = self.assumption
        if today is not None:
            d["days_left"] = self.days_left(today)
        return d


# ---- period generation ---------------------------------------------------

def financial_years(profile: CompanyProfile, until: date) -> Iterator[FinancialYear]:
    fy = profile.first_fy()
    while fy.start <= until:
        yield fy
        fy = FinancialYear.standard(fy.end.year)


def calendar_periods(frequency: str, start: date, until: date) -> Iterator[Period]:
    """Months, quarters (Apr-Jun ...) or half-years (Apr-Sep, Oct-Mar) overlapping [start, until]."""
    size = {"monthly": 1, "quarterly": 3, "half_yearly": 6}[frequency]
    fy = FinancialYear.containing(start)
    cursor = fy.start
    while cursor <= until:
        end = month_end(*_ym(add_months(cursor, size - 1)))
        if end >= start:
            p_fy = FinancialYear.containing(cursor)
            yield Period(cursor, end, _period_label(frequency, cursor, end, p_fy), p_fy)
        cursor = add_months(cursor, size, 1)


def _ym(d: date) -> tuple[int, int]:
    return d.year, d.month


def _period_label(frequency: str, start: date, end: date, fy: FinancialYear) -> str:
    if frequency == "monthly":
        return start.strftime("%b %Y")
    if frequency == "quarterly":
        q = (start.month - 4) % 12 // 3 + 1
        return f"Q{q} FY {fy.label}"
    half = "H1" if start.month == 4 else "H2"
    return f"{half} FY {fy.label}"


def _quarter_month(d: date) -> int:
    """1, 2 or 3: position of the month within its FY quarter."""
    return (d.month - 4) % 3 + 1


# ---- due-date arithmetic -------------------------------------------------

def agm_deadline(fy: FinancialYear, first: bool = False) -> date:
    """Last date for the AGM: 6 months after FY end, or 9 months for the first AGM (s.96(1))."""
    return add_months(fy.end, 9 if first else 6, "last")


def _apply_offset(anchor: date, due: dict, profile: CompanyProfile) -> date:
    if "offset_days" in due:
        return anchor + timedelta(days=due["offset_days"])
    if "months" in due:
        day = due.get("day", "last")
        by_state = due.get("day_by_state_category")
        if by_state:
            cat = profile.gst.state_category()
            day = by_state.get(cat, day)
        return add_months(anchor, due["months"], day)
    return anchor


class Calendar:
    def __init__(self, profile: CompanyProfile, rules: RuleSet | None = None):
        self.profile = profile
        self.rules = rules or RuleSet.bundled()

    def deadlines(self, start: date, end: date) -> list[Deadline]:
        """All deadlines for the profile with a due date in [start, end], sorted by date."""
        out: list[Deadline] = []
        for rule in self.rules.applicable(self.profile):
            for dl in self._occurrences(rule, end):
                if start <= dl.due_date <= end:
                    out.append(dl)
        out.sort(key=lambda d: (d.due_date, d.rule.authority, d.rule.form))
        return out

    def upcoming(self, today: date, days: int = 90) -> list[Deadline]:
        return self.deadlines(today, today + timedelta(days=days))

    # --------------------------------------------------------------------

    def _occurrences(self, rule: Rule, until: date) -> Iterator[Deadline]:
        p = self.profile
        optional = rule.is_optional_for(p)
        anchor = rule.due["anchor"]
        assumption = ""
        if rule.due.get("day_by_state_category") and p.gst.state_category() is None:
            assumption = "GST state unknown; earliest state due date used"

        if rule.frequency == "once":
            base = p.incorporation_date
            yield Deadline(rule, _apply_offset(base, rule.due, p), "one-time", optional, assumption)
            return

        if rule.frequency == "triennial":
            last = (
                FinancialYear.parse_label(p.dir3_kyc_last_fy)
                if p.dir3_kyc_last_fy
                else DEFAULT_KYC_LAST_FY
            )
            if not p.dir3_kyc_last_fy:
                assumption = "last KYC assumed in FY 2025-26"
            fy_start = last + 3
            while date(fy_start, 4, 1) <= until:
                fy = FinancialYear.standard(fy_start - 1)  # due after the close of this FY
                yield Deadline(rule, _apply_offset(fy.end, rule.due, p), f"FY {fy.label}", optional, assumption)
                fy_start += 3
            return

        if rule.frequency == "annual":
            gst_start = p.gst.registration_date if rule.authority == "GST" else None
            for fy in financial_years(p, until):
                if gst_start and fy.end < gst_start:
                    continue
                if rule.done_when_agm_held and fy.label in p.agm_dates:
                    continue
                base, note = self._annual_anchor(anchor, fy)
                yield Deadline(
                    rule, _apply_offset(base, rule.due, p), f"FY {fy.label}", optional, note or assumption
                )
            return

        start = p.incorporation_date
        if rule.authority == "GST" and p.gst.registration_date:
            start = p.gst.registration_date
        for period in calendar_periods(rule.frequency, start, until):
            if rule.quarter_months and _quarter_month(period.start) not in rule.quarter_months:
                continue
            yield Deadline(rule, _apply_offset(period.end, rule.due, p), period.label, optional, assumption)

    def _annual_anchor(self, anchor: str, fy: FinancialYear) -> tuple[date, str]:
        if anchor in ("fy_end", "period_end"):
            return fy.end, ""
        # The 9-month first-AGM allowance does not help an OPC, which holds no AGM at all.
        first = fy == self.profile.first_fy() and self.profile.entity_type is not EntityType.OPC
        if anchor == "agm_deadline":
            return agm_deadline(fy, first), ""
        if anchor == "agm":
            actual = self.profile.agm_dates.get(fy.label)
            if actual:
                return actual, ""
            return agm_deadline(fy, first), "AGM date not set; last permissible AGM date assumed"
        raise ValueError(f"anchor {anchor!r} is not valid for annual rules")
