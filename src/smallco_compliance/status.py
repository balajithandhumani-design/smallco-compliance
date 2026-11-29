"""Which filings have been done. Stored as a small JSON file next to the profile.

    {
      "aoc-4-opc": {"FY 2025-26": {"filed_on": "2026-09-20", "reference": "SRN F12345678"}},
      "gstr-1-qrmp": {"Q2 FY 2026-27": {"filed_on": "2026-10-12"}}
    }

Keys are rule ids and the period labels printed by the CLI.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .schedule import Deadline


def default_status_path(profile_path: str | Path) -> Path:
    p = Path(profile_path)
    return p.with_name(p.stem + ".status.json")


@dataclass
class FilingStatus:
    path: Path | None = None
    records: dict[str, dict[str, dict]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> "FilingStatus":
        path = Path(path)
        if not path.exists():
            return cls(path=path)
        return cls(path=path, records=json.loads(path.read_text(encoding="utf-8") or "{}"))

    def save(self) -> None:
        if self.path is None:
            raise ValueError("no path to save filing status to")
        self.path.write_text(json.dumps(self.records, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def is_filed(self, deadline: Deadline) -> bool:
        return deadline.period in self.records.get(deadline.rule.id, {})

    def filed_on(self, deadline: Deadline) -> date | None:
        rec = self.records.get(deadline.rule.id, {}).get(deadline.period)
        return date.fromisoformat(rec["filed_on"]) if rec and rec.get("filed_on") else None

    def mark(self, rule_id: str, period: str, filed_on: date, reference: str | None = None) -> None:
        rec: dict = {"filed_on": filed_on.isoformat()}
        if reference:
            rec["reference"] = reference
        self.records.setdefault(rule_id, {})[period] = rec

    def unmark(self, rule_id: str, period: str) -> bool:
        periods = self.records.get(rule_id, {})
        if period not in periods:
            return False
        del periods[period]
        if not periods:
            del self.records[rule_id]
        return True

    def pending(self, deadlines: list[Deadline]) -> list[Deadline]:
        return [d for d in deadlines if not self.is_filed(d)]
