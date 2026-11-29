"""Return periods: which months a GSTR-1 / GSTR-3B covers and how the portal names them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..fy import FinancialYear, month_end
from ..profile import CompanyProfile, GSTScheme


@dataclass(frozen=True)
class ReturnPeriod:
    start: date
    end: date
    quarterly: bool

    @property
    def fp(self) -> str:
        """Portal 'financial period' code: MMYYYY of the last month (quarterly returns use the quarter's last month)."""
        return f"{self.end.month:02d}{self.end.year}"

    @property
    def label(self) -> str:
        if self.quarterly:
            fy = FinancialYear.containing(self.start)
            q = (self.start.month - 4) % 12 // 3 + 1
            return f"Q{q} FY {fy.label} ({self.start:%b}-{self.end:%b %Y})"
        return f"{self.start:%B %Y}"

    @property
    def fy(self) -> FinancialYear:
        return FinancialYear.containing(self.start)


def parse_period(text: str, profile: CompanyProfile) -> ReturnPeriod:
    """'2026-11' -> November 2026. For a QRMP profile, any month expands to its quarter."""
    try:
        year, month = (int(x) for x in text.strip().split("-"))
        date(year, month, 1)
    except (ValueError, TypeError):
        raise ValueError(f"period {text!r} must look like YYYY-MM, e.g. 2026-11") from None
    if profile.gst.scheme is GSTScheme.QRMP:
        first = month - (month - 1) % 3  # quarters start Apr, Jul, Oct, Jan
        return ReturnPeriod(date(year, first, 1), month_end(year, first + 2), True)
    return ReturnPeriod(date(year, month, 1), month_end(year, month), False)
