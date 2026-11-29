"""Company profile: the facts about an entity that decide which filings apply and when."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Any

from .data import load_data
from .fy import FinancialYear


class EntityType(str, Enum):
    OPC = "opc"
    PRIVATE_LIMITED = "private_limited"
    PUBLIC_UNLISTED = "public_unlisted"
    SECTION8 = "section8"
    LLP = "llp"

    @property
    def is_company(self) -> bool:
        return self is not EntityType.LLP


class GSTScheme(str, Enum):
    REGULAR = "regular"          # monthly GSTR-1 and GSTR-3B
    QRMP = "qrmp"                # quarterly returns, monthly payment
    COMPOSITION = "composition"  # CMP-08 quarterly, GSTR-4 annual


@dataclass
class GSTRegistration:
    registered: bool = False
    scheme: GSTScheme = GSTScheme.REGULAR
    state: str | None = None
    gstin: str | None = None
    registration_date: date | None = None

    def state_category(self) -> str | None:
        """'X' or 'Y' for the QRMP GSTR-3B due date, or None if unknown."""
        if not self.state:
            return None
        states = load_data("gst_states")
        wanted = self.state.strip().lower()
        for cat in ("X", "Y"):
            if wanted in (s.lower() for s in states[cat]):
                return cat
        return None


@dataclass
class ReminderSettings:
    days_before: tuple[int, ...] = (7, 3, 1, 0)   # remind when a deadline is this many days away
    overdue_every_days: int = 7                  # repeat overdue reminders this often (0 = every run)
    include_optional: bool = False               # remind about optional filings such as IFF
    email_to: tuple[str, ...] = ()
    whatsapp_to: tuple[str, ...] = ()            # numbers in international format, e.g. 919800000000

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ReminderSettings":
        raw = dict(raw)
        for key in ("days_before", "email_to", "whatsapp_to"):
            if key in raw:
                value = raw[key]
                raw[key] = tuple([value] if isinstance(value, (str, int)) else value)
        return cls(**raw)


@dataclass
class CompanyProfile:
    name: str
    entity_type: EntityType
    incorporation_date: date
    turnover_inr: int = 0
    paid_up_capital_inr: int = 0
    gst: GSTRegistration = field(default_factory=GSTRegistration)
    # Facts that switch individual filings on.
    has_loans_or_deposits: bool = False       # DPT-3
    has_msme_dues: bool = False               # MSME-1
    auditor_appointed_at_next_agm: bool = False  # ADT-1
    is_holding_or_subsidiary: bool = False    # excludes small-company status
    dir3_kyc_last_fy: str | None = None       # e.g. "2025-26"
    # Actual AGM dates keyed by FY label ("2025-26"); otherwise the statutory last date is assumed.
    agm_dates: dict[str, date] = field(default_factory=dict)
    reminders: ReminderSettings = field(default_factory=ReminderSettings)
    # Only report deadlines from this date as overdue (e.g. the day you started using the tool).
    tracking_since: date | None = None

    # ---- derived facts -------------------------------------------------

    @property
    def is_small_company(self) -> bool:
        """Small company under s.2(85), using thresholds.toml."""
        if self.entity_type is not EntityType.PRIVATE_LIMITED or self.is_holding_or_subsidiary:
            return False
        t = load_data("thresholds")["small_company"]
        return (
            self.paid_up_capital_inr <= t["max_paid_up_capital"]
            and self.turnover_inr <= t["max_turnover"]
        )

    def first_fy(self) -> FinancialYear:
        return FinancialYear.first_for(self.incorporation_date)

    def warnings(self) -> list[str]:
        """Sanity checks on the profile that a user should know about."""
        out: list[str] = []
        t = load_data("thresholds")["gst"]
        if self.gst.registered:
            if self.gst.scheme is GSTScheme.QRMP and self.turnover_inr > t["qrmp_max_turnover"]:
                out.append("QRMP is only available up to Rs 5 crore aggregate turnover; you may need to file monthly.")
            if self.gst.scheme is GSTScheme.COMPOSITION:
                special = self.gst.state and self.gst.state.strip().lower() in (
                    s.lower() for s in load_data("gst_states")["composition_special"]
                )
                limit = t["composition_max_turnover_special"] if special else t["composition_max_turnover"]
                if self.turnover_inr > limit:
                    out.append(f"Turnover exceeds the composition limit of Rs {limit:,}; check eligibility.")
            if self.gst.scheme is GSTScheme.QRMP and self.gst.state_category() is None:
                out.append("GST state not set or not recognised; QRMP GSTR-3B date assumed to be the 22nd.")
        if self.dir3_kyc_last_fy is None:
            out.append("dir3_kyc_last_fy not set; DIR-3 KYC assumed next due 30 June 2028 (filers of FY 2025-26).")
        return out

    # ---- loading -------------------------------------------------------

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "CompanyProfile":
        raw = dict(raw)
        gst_raw = dict(raw.pop("gst", {}) or {})
        if "scheme" in gst_raw:
            gst_raw["scheme"] = GSTScheme(gst_raw["scheme"])
        gst_raw["registration_date"] = _as_date(gst_raw.get("registration_date"))
        agm = {k: _as_date(v) for k, v in (raw.pop("agm_dates", {}) or {}).items()}
        reminders = ReminderSettings.from_dict(raw.pop("reminders", {}) or {})
        return cls(
            entity_type=EntityType(raw.pop("entity_type")),
            incorporation_date=_as_date(raw.pop("incorporation_date")),
            tracking_since=_as_date(raw.pop("tracking_since", None)),
            gst=GSTRegistration(**gst_raw),
            agm_dates=agm,
            reminders=reminders,
            **raw,
        )

    @classmethod
    def load(cls, path: str | Path) -> "CompanyProfile":
        with open(path, "rb") as f:
            return cls.from_dict(tomllib.load(f))


def _as_date(value: Any) -> date | None:
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(str(value))
