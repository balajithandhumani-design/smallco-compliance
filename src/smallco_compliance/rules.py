"""Compliance rules loaded from the TOML data files, and the logic that decides whether one applies."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .data import load_data
from .profile import CompanyProfile

RULE_FILES = ("mca", "gst")
FREQUENCIES = {"once", "monthly", "quarterly", "half_yearly", "annual", "triennial"}
ANCHORS = {"incorporation", "period_end", "fy_end", "agm", "agm_deadline", "kyc_cycle"}


@dataclass(frozen=True)
class Rule:
    id: str
    form: str
    title: str
    authority: str
    frequency: str
    due: dict[str, Any]
    law: str = ""
    notes: str = ""
    source: str = ""
    confidence: str = "high"
    entity_types: tuple[str, ...] = ()
    gst_schemes: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()
    small_company: bool | None = None
    turnover_above: int | None = None
    optional: bool = False
    optional_at_or_below_turnover: int | None = None
    quarter_months: tuple[int, ...] = ()
    done_when_agm_held: bool = False   # drop the deadline once the profile records an AGM date

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Rule":
        raw = dict(raw)
        for key in ("entity_types", "gst_schemes", "requires", "quarter_months"):
            if key in raw:
                raw[key] = tuple(raw[key])
        rule = cls(**raw)
        rule.validate()
        return rule

    def validate(self) -> None:
        if self.frequency not in FREQUENCIES:
            raise ValueError(f"{self.id}: unknown frequency {self.frequency!r}")
        if self.due.get("anchor") not in ANCHORS:
            raise ValueError(f"{self.id}: unknown due anchor {self.due.get('anchor')!r}")
        if self.confidence not in {"high", "verify"}:
            raise ValueError(f"{self.id}: confidence must be 'high' or 'verify'")
        if self.authority == "GST" and not self.gst_schemes:
            raise ValueError(f"{self.id}: GST rules must list gst_schemes")

    @property
    def needs_verification(self) -> bool:
        return self.confidence == "verify"

    def applies_to(self, profile: CompanyProfile) -> bool:
        if self.entity_types and profile.entity_type.value not in self.entity_types:
            return False
        if self.authority == "GST":
            if not profile.gst.registered or profile.gst.scheme.value not in self.gst_schemes:
                return False
        if self.small_company is not None and profile.is_small_company != self.small_company:
            return False
        if self.turnover_above is not None and profile.turnover_inr <= self.turnover_above:
            return False
        return all(bool(getattr(profile, flag)) for flag in self.requires)

    def is_optional_for(self, profile: CompanyProfile) -> bool:
        if self.optional:
            return True
        limit = self.optional_at_or_below_turnover
        return limit is not None and profile.turnover_inr <= limit


@dataclass
class RuleSet:
    rules: list[Rule] = field(default_factory=list)

    @classmethod
    def bundled(cls) -> "RuleSet":
        rules: list[Rule] = []
        for name in RULE_FILES:
            rules.extend(Rule.from_dict(r) for r in load_data(name).get("rule", []))
        ids = [r.id for r in rules]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate rule ids: {sorted(dupes)}")
        return cls(rules)

    def applicable(self, profile: CompanyProfile) -> list[Rule]:
        return [r for r in self.rules if r.applies_to(profile)]

    def get(self, rule_id: str) -> Rule:
        for r in self.rules:
            if r.id == rule_id:
                return r
        raise KeyError(rule_id)
