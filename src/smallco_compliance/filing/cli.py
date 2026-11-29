"""CLI commands for filing preparation.

    smallco-compliance gst prepare PROFILE --sales S.csv [--purchases P.csv] --period 2026-11 [--out DIR]
    smallco-compliance gst validate PROFILE --sales S.csv [--purchases P.csv]
    smallco-compliance mca aoc4|mgt7a PROFILE --records R.toml --fy 2025-26 [--out DIR]
    smallco-compliance mca dir3kyc PROFILE --records R.toml [--out DIR]
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from ..profile import CompanyProfile
from . import gst_report, mca
from .ledger import read_purchases, read_sales


def _gst_prepare(args: argparse.Namespace) -> int:
    profile = CompanyProfile.load(args.profile)
    try:
        pack = gst_report.prepare(profile, args.period, args.sales, args.purchases)
    except ValueError as e:
        print(f"error: {e}")
        return 2
    files = gst_report.write(pack, args.out)
    for i in pack.issues:
        print(i)
    if pack.errors:
        print(f"\n{len(pack.errors)} error(s): no return files written. Details in {files[-1]}")
        return 1
    so = pack.set_off
    print(f"\n{profile.name}: GST returns for {pack.period.label}")
    for f in files:
        print(f"  wrote {f}")
    print(f"  cash to pay with GSTR-3B: Rs {sum(so.cash.values()):,.2f}")
    print(f"\nNext: upload the GSTR-1 JSON on the GST portal (Returns > GSTR-1 > Prepare Offline > Upload).")
    print(f"Step-by-step instructions are in {files[-1]}.")
    return 0


def _gst_validate(args: argparse.Namespace) -> int:
    profile = CompanyProfile.load(args.profile)
    gstin = (profile.gst.gstin or "").upper()
    if not gstin:
        print("error: set gst.gstin in the profile")
        return 2
    issues = read_sales(args.sales, gstin, profile.turnover_inr).issues
    if args.purchases:
        issues += read_purchases(args.purchases, gstin).issues
    for i in issues:
        print(i)
    errors = sum(1 for i in issues if i.severity == "error")
    print(f"\n{errors} error(s), {len(issues) - errors} warning(s)")
    return 1 if errors else 0


def _mca(args: argparse.Namespace) -> int:
    profile = CompanyProfile.load(args.profile)
    rec = mca.Records.load(args.records)
    if args.form == "dir3kyc":
        pack = mca.dir3kyc(profile, rec, args.today or date.today())
    else:
        if not args.fy:
            print("error: --fy is required, e.g. --fy 2025-26")
            return 2
        pack = (mca.aoc4 if args.form == "aoc4" else mca.mgt7a)(profile, rec, args.fy)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = pack.form.replace(" ", "_") + (f"_FY{pack.fy}" if pack.fy else "")
    (out / f"{stem}.json").write_text(json.dumps(pack.to_dict(), indent=1), encoding="utf-8")
    (out / f"{stem}.md").write_text(mca.render_markdown(pack, profile.name), encoding="utf-8")
    for e in pack.errors:
        print(f"ERROR: {e}")
    for w in pack.warnings:
        print(f"WARNING: {w}")
    for f, d in pack.due:
        print(f"{f} due {d:%d %b %Y}")
    print(f"wrote {out / (stem + '.md')} and {stem}.json")
    return 1 if pack.errors else 0


def register(sub: argparse._SubParsersAction) -> None:
    gst = sub.add_parser("gst", help="prepare GST returns (GSTR-1, GSTR-3B) from sales / purchase CSVs")
    gsub = gst.add_subparsers(dest="gst_command", required=True)
    p = gsub.add_parser("prepare", help="build GSTR-1 and GSTR-3B JSON plus a filing worksheet")
    p.add_argument("profile")
    p.add_argument("--sales", required=True, help="sales register CSV")
    p.add_argument("--purchases", help="purchase register CSV (for ITC)")
    p.add_argument("--period", required=True, help="YYYY-MM; for QRMP any month of the quarter")
    p.add_argument("--out", default="filings", help="output folder (default ./filings)")
    p.set_defaults(func=_gst_prepare)
    v = gsub.add_parser("validate", help="check the sales / purchase CSVs without building returns")
    v.add_argument("profile")
    v.add_argument("--sales", required=True)
    v.add_argument("--purchases")
    v.set_defaults(func=_gst_validate)

    m = sub.add_parser("mca", help="prepare MCA form data (AOC-4, MGT-7A, DIR-3 KYC) from a records file")
    m.add_argument("form", choices=["aoc4", "mgt7a", "dir3kyc"])
    m.add_argument("profile")
    m.add_argument("--records", required=True, help="company records TOML (directors, members, financials)")
    m.add_argument("--fy", help="financial year, e.g. 2025-26 (AOC-4 and MGT-7A)")
    m.add_argument("--today", type=date.fromisoformat, help=argparse.SUPPRESS)
    m.add_argument("--out", default="filings")
    m.set_defaults(func=_mca)
