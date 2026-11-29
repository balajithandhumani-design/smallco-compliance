"""Command line interface.

    smallco-compliance upcoming PROFILE.toml [--from 2026-12-01] [--days 90] [--json]
    smallco-compliance rules [--authority MCA|GST]
    smallco-compliance check PROFILE.toml
    smallco-compliance intake SUBMISSION.json [--out clients/acme] [--force]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date

from .profile import CompanyProfile
from .rules import RuleSet
from .schedule import Calendar

VERIFY_MARK = "(!)"


def _cmd_upcoming(args: argparse.Namespace) -> int:
    profile = CompanyProfile.load(args.profile)
    today = args.from_date or date.today()
    deadlines = Calendar(profile).upcoming(today, args.days)
    if args.json:
        json.dump(
            {
                "company": profile.name,
                "from": today.isoformat(),
                "days": args.days,
                "warnings": profile.warnings(),
                "deadlines": [d.to_dict(today) for d in deadlines],
            },
            sys.stdout,
            indent=2,
        )
        print()
        return 0

    print(f"{profile.name} ({profile.entity_type.value}): deadlines {today} to +{args.days} days\n")
    for w in profile.warnings():
        print(f"  note: {w}")
    if profile.warnings():
        print()
    if not deadlines:
        print("  Nothing due in this window.")
        return 0
    rows = [
        (
            d.due_date.isoformat(),
            f"{d.days_left(today)}d",
            d.rule.authority,
            d.rule.form + (" [optional]" if d.optional else ""),
            d.period,
            VERIFY_MARK if d.rule.needs_verification else "",
        )
        for d in deadlines
    ]
    headers = ("Due", "In", "Auth", "Form", "Period", "Check")
    widths = [max(len(str(x)) for x in col) for col in zip(headers, *rows)]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*headers).rstrip())
    print(fmt.format(*("-" * w for w in widths)).rstrip())
    for r in rows:
        print(fmt.format(*r).rstrip())
    if any(d.rule.needs_verification for d in deadlines):
        print(f"\n{VERIFY_MARK} = deadline not fully certain or recently changed; check before relying on it.")
    print("Statutory dates only: government extensions and holidays are not applied.")
    return 0


def _cmd_rules(args: argparse.Namespace) -> int:
    for r in RuleSet.bundled().rules:
        if args.authority and r.authority != args.authority.upper():
            continue
        mark = f" {VERIFY_MARK}" if r.needs_verification else ""
        print(f"{r.id:<22} {r.authority:<4} {r.form:<16} {r.frequency:<12} {r.title}{mark}")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    p = CompanyProfile.load(args.profile)
    print(f"Name:           {p.name}")
    print(f"Entity type:    {p.entity_type.value}")
    print(f"Incorporated:   {p.incorporation_date}  (first FY {p.first_fy().label}, ends {p.first_fy().end})")
    print(f"Small company:  {'yes' if p.is_small_company else 'no'}")
    gst = p.gst
    if gst.registered:
        cat = gst.state_category()
        print(f"GST:            {gst.scheme.value}, state {gst.state or '?'}" + (f" (category {cat})" if cat else ""))
    else:
        print("GST:            not registered")
    print("\nApplicable rules:")
    for r in RuleSet.bundled().applicable(p):
        print(f"  {r.authority:<4} {r.form:<16} {r.title}")
    for w in p.warnings():
        print(f"\nnote: {w}")
    return 0


def _cmd_intake(args: argparse.Namespace) -> int:
    from pathlib import Path

    from .intake import IntakeError, load_submission

    try:
        sub = load_submission(Path(args.submission))
    except (IntakeError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    out = Path(args.out) if args.out else Path("clients") / sub.slug()
    targets = [out / "profile.toml", out / "records.toml"]
    existing = [t for t in targets if t.exists()]
    if existing and not args.force:
        print(f"error: {existing[0]} already exists (use --force to overwrite)", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    targets[0].write_text(sub.profile_toml(), encoding="utf-8")
    targets[1].write_text(sub.records_toml(), encoding="utf-8")
    company = sub.company
    print(f"{company.name} ({company.entity_type.value}), submission {sub.ref or '-'}")
    print(f"  wrote {targets[0]}")
    print(f"  wrote {targets[1]}  (private: PANs, DINs, contacts)")
    for p in sub.problems:
        print(f"  check: {p}")
    for w in company.warnings():
        print(f"  note: {w}")
    today = date.today()
    upcoming = Calendar(company).upcoming(today, args.days)
    print(f"\nNext {args.days} days:")
    for d in upcoming:
        print(f"  {d.due_date}  {d.rule.authority:<4} {d.rule.form}{' [optional]' if d.optional else ''}  ({d.period})")
    if not upcoming:
        print("  nothing due")
    return 1 if sub.problems else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="smallco-compliance", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    up = sub.add_parser("upcoming", help="list upcoming deadlines for a company profile")
    up.add_argument("profile", help="path to a company profile TOML file")
    up.add_argument("--from", dest="from_date", type=date.fromisoformat, help="start date (default today)")
    up.add_argument("--days", type=int, default=90, help="look-ahead window in days (default 90)")
    up.add_argument("--json", action="store_true", help="machine-readable output")
    up.set_defaults(func=_cmd_upcoming)

    ru = sub.add_parser("rules", help="list all bundled rules")
    ru.add_argument("--authority", choices=["MCA", "GST", "mca", "gst"])
    ru.set_defaults(func=_cmd_rules)

    ch = sub.add_parser("check", help="show how a profile is classified and which rules apply")
    ch.add_argument("profile")
    ch.set_defaults(func=_cmd_check)

    it = sub.add_parser("intake", help="turn an onboarding form submission (JSON) into profile.toml + records.toml")
    it.add_argument("submission", help="submission JSON from the onboarding form")
    it.add_argument("--out", help="output folder (default clients/<company-name>)")
    it.add_argument("--force", action="store_true", help="overwrite existing files")
    it.add_argument("--days", type=int, default=90, help="deadline preview window (default 90)")
    it.set_defaults(func=_cmd_intake)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
