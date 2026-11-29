"""Command line interface.

    smallco-compliance upcoming PROFILE.toml [--from 2026-12-01] [--days 90] [--json]
    smallco-compliance overdue PROFILE.toml [--since 2026-04-01] [--json]
    smallco-compliance mark-filed PROFILE.toml RULE_ID "PERIOD" [--on 2026-10-12] [--ref SRN]
    smallco-compliance ics PROFILE.toml [-o deadlines.ics] [--days 365]
    smallco-compliance remind PROFILE.toml [--channel email --channel whatsapp] [--dry-run]
    smallco-compliance rules [--authority MCA|GST]
    smallco-compliance check PROFILE.toml

Filing status is kept in PROFILE.status.json next to the profile (override with --status).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta

from .ics import to_ics
from .notify import CHANNELS, deliver
from .profile import CompanyProfile
from .remind import build_digest, overdue
from .rules import RuleSet
from .schedule import Calendar
from .status import FilingStatus, default_status_path

VERIFY_MARK = "(!)"


def _status(args: argparse.Namespace) -> FilingStatus:
    return FilingStatus.load(args.status or default_status_path(args.profile))


def _cmd_upcoming(args: argparse.Namespace) -> int:
    profile = CompanyProfile.load(args.profile)
    today = args.from_date or date.today()
    deadlines = Calendar(profile).upcoming(today, args.days)
    if not args.show_filed:
        deadlines = _status(args).pending(deadlines)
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


def _cmd_overdue(args: argparse.Namespace) -> int:
    profile = CompanyProfile.load(args.profile)
    today = args.as_of or date.today()
    items = overdue(profile, _status(args), today, since=args.since)
    if args.json:
        json.dump([{**d.to_dict(today), "late_fee_estimate": f.amount if f else None,
                    "late_fee_basis": f.basis if f else ""} for d, f in items], sys.stdout, indent=2)
        print()
        return 1 if items else 0
    if not items:
        print(f"{profile.name}: nothing overdue.")
        return 0
    print(f"{profile.name}: {len(items)} overdue as of {today}\n")
    for d, fee in items:
        late = (today - d.due_date).days
        print(f"  {d.due_date}  {late:>4}d late  {d.rule.authority:<4} {d.rule.form:<16} {d.period}")
        print(f"      rule id: {d.rule.id}")
        if fee:
            print(f"      late fee: {fee.describe()}" + (f" {VERIFY_MARK}" if fee.needs_verification else ""))
            if fee.interest:
                print(f"      {fee.interest}")
    print("\nAlready filed? smallco-compliance mark-filed PROFILE RULE_ID \"PERIOD\"")
    print("Late fee figures are estimates; check the portal before paying.")
    return 1


def _cmd_mark_filed(args: argparse.Namespace) -> int:
    rules = RuleSet.bundled()
    try:
        rules.get(args.rule_id)
    except KeyError:
        print(f"unknown rule id {args.rule_id!r}; see `smallco-compliance rules`", file=sys.stderr)
        return 2
    status = _status(args)
    if args.undo:
        if not status.unmark(args.rule_id, args.period):
            print(f"{args.rule_id} {args.period!r} was not marked as filed", file=sys.stderr)
            return 1
        status.save()
        print(f"Unmarked {args.rule_id} for {args.period}.")
        return 0
    profile = CompanyProfile.load(args.profile)
    horizon = date.today() + timedelta(days=4 * 366)
    known = {
        d.period
        for d in Calendar(profile, rules).deadlines(profile.incorporation_date, horizon)
        if d.rule.id == args.rule_id
    }
    if args.period not in known:
        print(f"warning: no {args.rule_id} deadline for period {args.period!r} in this profile's calendar",
              file=sys.stderr)
    status.mark(args.rule_id, args.period, args.on or date.today(), args.ref)
    status.save()
    print(f"Marked {args.rule_id} for {args.period} as filed in {status.path}.")
    return 0


def _cmd_ics(args: argparse.Namespace) -> int:
    profile = CompanyProfile.load(args.profile)
    start = args.from_date or date.today()
    deadlines = Calendar(profile).upcoming(start, args.days)
    if not args.include_optional:
        deadlines = [d for d in deadlines if not d.optional]
    text = to_ics(profile, deadlines, tuple(args.alarm))
    if args.output in (None, "-"):
        sys.stdout.write(text)
    else:
        with open(args.output, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        print(f"Wrote {len(deadlines)} deadlines to {args.output}")
    return 0


def _cmd_remind(args: argparse.Namespace) -> int:
    profile = CompanyProfile.load(args.profile)
    today = args.as_of or date.today()
    digest = build_digest(profile, _status(args), today, all_overdue=args.all_overdue)
    if digest.empty:
        print(f"{profile.name}: no reminders today ({today}).")
        return 0
    channels = args.channel or ["stdout"]
    if args.dry_run:
        print(f"[dry run] would send via {', '.join(channels)}:\n")
        print(digest.text())
        return 0
    errors = deliver(digest, channels)
    return 1 if errors else 0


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="smallco-compliance", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    up = sub.add_parser("upcoming", help="list upcoming deadlines for a company profile")
    up.add_argument("profile", help="path to a company profile TOML file")
    up.add_argument("--from", dest="from_date", type=date.fromisoformat, help="start date (default today)")
    up.add_argument("--days", type=int, default=90, help="look-ahead window in days (default 90)")
    up.add_argument("--json", action="store_true", help="machine-readable output")
    up.add_argument("--show-filed", action="store_true", help="include deadlines already marked as filed")
    up.add_argument("--status", help="filing status file (default PROFILE.status.json)")
    up.set_defaults(func=_cmd_upcoming)

    od = sub.add_parser("overdue", help="list missed deadlines not marked as filed, with late fee estimates")
    od.add_argument("profile")
    od.add_argument("--since", type=date.fromisoformat, help="ignore deadlines before this date")
    od.add_argument("--as-of", type=date.fromisoformat, help="treat this date as today")
    od.add_argument("--json", action="store_true")
    od.add_argument("--status")
    od.set_defaults(func=_cmd_overdue)

    mf = sub.add_parser("mark-filed", help="record that a filing has been made")
    mf.add_argument("profile")
    mf.add_argument("rule_id", help="rule id, e.g. gstr-3b-qrmp (see `rules`)")
    mf.add_argument("period", help='period label as printed, e.g. "Q2 FY 2026-27" or "FY 2025-26"')
    mf.add_argument("--on", type=date.fromisoformat, help="date filed (default today)")
    mf.add_argument("--ref", help="acknowledgement / SRN / ARN")
    mf.add_argument("--undo", action="store_true", help="remove the record instead")
    mf.add_argument("--status")
    mf.set_defaults(func=_cmd_mark_filed)

    ic = sub.add_parser("ics", help="export deadlines as an .ics calendar file")
    ic.add_argument("profile")
    ic.add_argument("-o", "--output", help="output file (default stdout)")
    ic.add_argument("--from", dest="from_date", type=date.fromisoformat)
    ic.add_argument("--days", type=int, default=365)
    ic.add_argument("--alarm", type=int, action="append", default=None,
                    help="days-before alarm, repeatable (default 7 and 1)")
    ic.add_argument("--include-optional", action="store_true")
    ic.set_defaults(func=_cmd_ics)

    rm = sub.add_parser("remind", help="send today's reminders (run daily from cron or GitHub Actions)")
    rm.add_argument("profile")
    rm.add_argument("--channel", action="append", choices=sorted(CHANNELS),
                    help="repeatable; default stdout. Credentials come from environment variables.")
    rm.add_argument("--as-of", type=date.fromisoformat, help="treat this date as today")
    rm.add_argument("--all-overdue", action="store_true", help="include every overdue item, not just on repeat days")
    rm.add_argument("--dry-run", action="store_true", help="print what would be sent")
    rm.add_argument("--status")
    rm.set_defaults(func=_cmd_remind)

    ru = sub.add_parser("rules", help="list all bundled rules")
    ru.add_argument("--authority", choices=["MCA", "GST", "mca", "gst"])
    ru.set_defaults(func=_cmd_rules)

    ch = sub.add_parser("check", help="show how a profile is classified and which rules apply")
    ch.add_argument("profile")
    ch.set_defaults(func=_cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if getattr(args, "alarm", "unset") is None:
        args.alarm = [7, 1]
    return args.func(args)
