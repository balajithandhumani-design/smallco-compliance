"""Indian financial year helpers (1 April to 31 March)."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date


def add_months(d: date, months: int, day: int | str | None = None) -> date:
    """Move ``d`` forward by ``months``. ``day`` may be an int (clamped to month length) or 'last'."""
    m = d.month - 1 + months
    year, month = d.year + m // 12, m % 12 + 1
    last = calendar.monthrange(year, month)[1]
    if day is None:
        day = d.day
    if day == "last":
        day = last
    return date(year, month, min(int(day), last))


def month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


@dataclass(frozen=True)
class FinancialYear:
    start: date
    end: date

    @property
    def start_year(self) -> int:
        """The FY is identified by the calendar year in which it ends minus one: FY 2025-26 -> 2025."""
        return self.end.year - 1

    @property
    def label(self) -> str:
        return f"{self.start_year}-{str(self.end.year)[-2:]}"

    @classmethod
    def standard(cls, start_year: int) -> "FinancialYear":
        return cls(date(start_year, 4, 1), date(start_year + 1, 3, 31))

    @classmethod
    def containing(cls, d: date) -> "FinancialYear":
        return cls.standard(d.year if d.month >= 4 else d.year - 1)

    @classmethod
    def first_for(cls, incorporation: date) -> "FinancialYear":
        """First FY of a new entity.

        Companies Act s.2(41): a company incorporated on or after 1 January closes its first FY on
        31 March of the *following* year, so the first FY can run up to 15 months.
        """
        fy = cls.containing(incorporation)
        if incorporation.month <= 3:  # 1 Jan - 31 Mar
            fy = cls.standard(fy.start_year + 1)
        return cls(incorporation, fy.end)

    @staticmethod
    def parse_label(label: str) -> int:
        """'2025-26' -> 2025."""
        return int(label.split("-")[0])
