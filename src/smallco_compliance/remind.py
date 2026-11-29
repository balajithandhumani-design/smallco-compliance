"""Work out which reminders to send today. Designed to run once a day from cron or GitHub Actions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from .penalties import LateFee, estimate
from .profile import CompanyProfile
from .schedule import Calendar, Deadline
from .status import FilingStatus

OVERDUE_LOOKBACK_DAYS = 400


@dataclass
class Digest:
    profile: CompanyProfile
    today: date
    due_soon: list[Deadline] = field(default_factory=list)
    overdue: list[tuple[Deadline, LateFee | None]] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.due_soon and not self.overdue

    @property
    def subject(self) -> str:
        parts = []
        if self.due_soon:
            parts.append(f"{len(self.due_soon)} due soon")
        if self.overdue:
            parts.append(f"{len(self.overdue)} overdue")
        return f"[smallco-compliance] {self.profile.name}: " + (", ".join(parts) or "nothing due")

    def text(self) -> str:
        lines = [self.subject, ""]
        if self.overdue:
            lines.append("OVERDUE")
            for d, fee in self.overdue:
                late = (self.today - d.due_date).days
                line = f"- {d.rule.form} ({d.period}) was due {d.due_date:%d %b %Y}, {late} days ago."
                if fee and fee.amount is not None:
                    line += f" Late fee so far: {fee.describe()}."
                if fee and fee.interest:
                    line += f" {fee.interest}"
                lines.append(line)
            lines.append("")
        if self.due_soon:
            lines.append("DUE SOON")
            for d in self.due_soon:
                left = d.days_left(self.today)
                when = "today" if left == 0 else ("tomorrow" if left == 1 else f"in {left} days")
                flag = " (check this date)" if d.rule.needs_verification else ""
                opt = " [optional]" if d.optional else ""
                lines.append(f"- {d.rule.form}{opt} ({d.period}) due {when}, {d.due_date:%d %b %Y}{flag}. {d.rule.title}.")
            lines.append("")
        lines.append("Mark a filing as done: smallco-compliance mark-filed PROFILE RULE_ID \"PERIOD\"")
        lines.append("Statutory dates only; government extensions are not applied. Not legal advice.")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "company": self.profile.name,
            "date": self.today.isoformat(),
            "subject": self.subject,
            "due_soon": [d.to_dict(self.today) for d in self.due_soon],
            "overdue": [
                {**d.to_dict(self.today), "late_fee_estimate": fee.amount if fee else None,
                 "late_fee_basis": fee.basis if fee else ""}
                for d, fee in self.overdue
            ],
        }


def overdue(profile: CompanyProfile, status: FilingStatus, today: date,
            since: date | None = None) -> list[tuple[Deadline, LateFee | None]]:
    """Unfiled deadlines that have passed, with an estimate of the late fee so far."""
    start = since or max(
        profile.incorporation_date,
        profile.tracking_since or date.min,
        today - timedelta(days=OVERDUE_LOOKBACK_DAYS),
    )
    past = Calendar(profile).deadlines(start, today - timedelta(days=1))
    return [(d, estimate(d, profile, today)) for d in status.pending(past) if not d.optional]


def build_digest(profile: CompanyProfile, status: FilingStatus, today: date,
                 all_overdue: bool = False) -> Digest:
    cfg = profile.reminders
    horizon = max(cfg.days_before or (0,))
    soon = status.pending(Calendar(profile).deadlines(today, today + timedelta(days=horizon)))
    soon = [d for d in soon if d.days_left(today) in cfg.days_before and (cfg.include_optional or not d.optional)]

    late = overdue(profile, status, today)
    if not all_overdue and cfg.overdue_every_days > 0:
        late = [
            (d, fee) for d, fee in late
            if (today - d.due_date).days == 1 or (today - d.due_date).days % cfg.overdue_every_days == 0
        ]
    return Digest(profile, today, soon, late)
