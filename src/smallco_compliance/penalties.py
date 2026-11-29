"""Estimate late fees for a missed deadline, from data/penalties.toml."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import lru_cache

from .data import load_data
from .profile import CompanyProfile
from .schedule import Deadline


@dataclass(frozen=True)
class LateFee:
    days_late: int
    amount: int | None      # None when there is no fee to estimate
    basis: str              # how the number was worked out
    notes: str = ""
    interest: str = ""
    needs_verification: bool = False

    def describe(self) -> str:
        if self.amount is None:
            return self.basis
        return f"about Rs {self.amount:,} ({self.basis})"


@lru_cache(maxsize=None)
def _index() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in load_data("penalties").get("penalty", []):
        for rule_id in p["rules"]:
            if rule_id in out:
                raise ValueError(f"rule {rule_id} has two penalty entries")
            out[rule_id] = p
    return out


def penalty_rule(rule_id: str) -> dict | None:
    return _index().get(rule_id)


def _tier(tiers: list[dict], value: int, key: str = "upto") -> dict:
    for t in tiers:
        if key not in t or value <= t[key]:
            return t
    return tiers[-1]


def estimate(deadline: Deadline, profile: CompanyProfile, as_of: date, filed_on: date | None = None) -> LateFee | None:
    """Late fee if filed on ``filed_on`` (default: ``as_of``). None if not late."""
    when = filed_on or as_of
    days = (when - deadline.due_date).days
    if days <= 0:
        return None
    p = penalty_rule(deadline.rule.id)
    if p is None:
        return LateFee(days, None, "no late fee data for this form yet", needs_verification=True)

    kind = p["type"]
    common = dict(notes=p.get("notes", ""), interest=p.get("interest", ""),
                  needs_verification=p.get("confidence") == "verify")

    if kind == "none":
        return LateFee(days, None, "no late fee", **common)

    if kind == "flat":
        return LateFee(days, int(p["amount"]), "fixed amount", **common)

    if kind == "per_day":
        spec = dict(p)
        if "tiers" in p:
            spec.update(_tier(p["tiers"], profile.turnover_inr))
        per_day = int(spec["per_day"])
        amount = per_day * days
        basis = f"Rs {per_day}/day x {days} days"
        cap = spec.get("cap")
        if "cap_pct_turnover" in spec:
            pct_cap = int(profile.turnover_inr * spec["cap_pct_turnover"] / 100)
            cap = pct_cap if cap is None else min(cap, pct_cap)
        if cap is not None and amount > cap:
            amount = int(cap)
            basis += f", capped at Rs {int(cap):,}"
        return LateFee(days, amount, basis, **common)

    if kind == "mca_slab":
        fee = int(_tier(p["normal_fee_by_capital"], profile.paid_up_capital_inr)["fee"])
        mult = int(_tier(p["multiples"], days, "upto_days")["multiple"])
        return LateFee(days, fee * mult, f"{mult} x normal fee of Rs {fee}, {days} days late", **common)

    raise ValueError(f"unknown penalty type {kind!r}")
