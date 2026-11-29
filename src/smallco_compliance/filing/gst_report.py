"""Write the GST filing pack: JSON files plus a Markdown worksheet with upload steps."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..profile import CompanyProfile, GSTScheme
from . import gstr1, gstr3b
from .gstin import gstin_errors, state_codes
from .ledger import Issue, read_purchases, read_sales
from .periods import ReturnPeriod, parse_period

HEAD_NAMES = gstr3b.HEAD_NAMES
HEADS_ORDER = gstr3b.HEADS


@dataclass
class GSTPack:
    profile: CompanyProfile
    period: ReturnPeriod
    issues: list[Issue] = field(default_factory=list)
    gstr1: dict[str, Any] | None = None
    gstr1_summary: dict[str, Any] | None = None
    gstr3b: dict[str, Any] | None = None
    set_off: gstr3b.SetOff | None = None

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]


def prepare(profile: CompanyProfile, period_text: str, sales_csv: str | Path, purchases_csv: str | Path | None = None) -> GSTPack:
    """Read the registers, validate, and build both returns. Returns are left as None on errors."""
    gst = profile.gst
    if not gst.registered:
        raise ValueError("this profile is not GST-registered")
    if gst.scheme is GSTScheme.COMPOSITION:
        raise ValueError("composition taxpayers file CMP-08 and GSTR-4, not GSTR-1 / GSTR-3B; not supported yet")
    if not gst.gstin:
        raise ValueError("set gst.gstin in the profile to prepare returns")
    gstin = gst.gstin.strip().upper()
    period = parse_period(period_text, profile)
    pack = GSTPack(profile, period)
    pack.issues += [Issue("error", e, "profile") for e in gstin_errors(gstin)]
    if pack.errors:
        return pack
    if gst.state and state_codes().get(gstin[:2], "").lower() != gst.state.strip().lower():
        pack.issues.append(Issue("warning", f"GSTIN state code {gstin[:2]} ({state_codes().get(gstin[:2])}) does not match profile state {gst.state}", "profile"))

    sales = read_sales(sales_csv, gstin, profile.turnover_inr)
    purchases = read_purchases(purchases_csv, gstin) if purchases_csv else None
    pack.issues += sales.issues + (purchases.issues if purchases else [])
    if pack.errors:
        return pack

    pack.gstr1, pack.gstr1_summary, i1 = gstr1.build_gstr1(gstin, period, sales)
    pack.gstr3b, extra, i3 = gstr3b.build_gstr3b(gstin, period, sales, purchases)
    pack.set_off = extra["set_off"]
    pack.issues += i1 + i3
    return pack


def write(pack: GSTPack, out_dir: str | Path) -> list[Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    tag = pack.period.fp
    if pack.gstr1 is not None:
        p = out / f"GSTR1_{pack.profile.gst.gstin}_{tag}.json"
        p.write_text(json.dumps(pack.gstr1, indent=1), encoding="utf-8")
        written.append(p)
    if pack.gstr3b is not None:
        p = out / f"GSTR3B_{pack.profile.gst.gstin}_{tag}.json"
        p.write_text(json.dumps(pack.gstr3b, indent=1), encoding="utf-8")
        written.append(p)
    p = out / f"GST_filing_pack_{tag}.md"
    p.write_text(render_markdown(pack), encoding="utf-8")
    written.append(p)
    return written


def _rs(x) -> str:
    d = Decimal(str(x))
    return f"{d:,.2f}"


def render_markdown(pack: GSTPack) -> str:
    p, per = pack.profile, pack.period
    lines = [f"# GST filing pack: {p.name}", "", f"GSTIN {p.gst.gstin}, {per.label} ({'quarterly, QRMP' if per.quarterly else 'monthly'})", ""]
    lines += ["> Prepared by smallco-compliance. Check every number against your books and the portal before you file. "
              "This is not legal advice.", ""]
    if pack.errors:
        lines += ["## Fix these first", "", "No returns were generated because the registers have errors:", ""]
        lines += [f"- {i}" for i in pack.errors] + [""]
    warnings = [i for i in pack.issues if i.severity == "warning"]
    if warnings:
        lines += ["## Check these", ""] + [f"- {i}" for i in warnings] + [""]
    if pack.errors:
        return "\n".join(lines)

    s = pack.gstr1_summary
    lines += [
        "## GSTR-1 summary", "",
        "| Table | Documents | Taxable value (Rs) |", "|---|---:|---:|",
        f"| 4 B2B | {s['b2b_invoices']} | {_rs(s['b2b_taxable'])} |",
        f"| 5 B2C large (inter-state) | {s['b2cl_invoices']} | {_rs(s['b2cl_taxable'])} |",
        f"| 7 B2C others | - | {_rs(s['b2cs_taxable'])} |",
        f"| 6A Exports | {s['export_invoices']} | {_rs(s['export_taxable'])} |",
        f"| 9B Credit/debit notes (registered) | {s['notes']} | - |",
        f"| 12 HSN summary, B2B / B2C | - | {_rs(s['hsn_b2b_taxable'])} / {_rs(s['hsn_b2c_taxable'])} |",
        "",
    ]

    sup = pack.gstr3b["sup_details"]
    lines += ["## GSTR-3B worksheet", "", "Compare each box with what the portal pre-fills. A difference usually means a missing invoice in GSTR-1 or GSTR-2B.", "",
              "| Box | Taxable value | IGST | CGST | SGST | Cess |", "|---|---:|---:|---:|---:|---:|"]
    rows = [("3.1(a) Outward taxable", sup["osup_det"]), ("3.1(b) Zero rated (exports, SEZ)", sup["osup_zero"]),
            ("3.1(c) Nil rated / exempt", sup["osup_nil_exmp"]), ("3.1(d) Inward reverse charge", sup["isup_rev"]),
            ("3.1(e) Non-GST outward", sup["osup_nongst"])]
    for name, t in rows:
        lines.append(f"| {name} | {_rs(t['txval'])} | " + " | ".join(_rs(t[h]) if h in t else "" for h in ("iamt", "camt", "samt", "csamt")) + " |")
    lines.append("")
    unreg = pack.gstr3b["inter_sup"]["unreg_details"]
    if unreg:
        lines += ["**3.2 Inter-state supplies to unregistered persons**", "", "| Place of supply | Taxable value | IGST |", "|---|---:|---:|"]
        lines += [f"| {u['pos']}-{state_codes().get(u['pos'], '?')} | {_rs(u['txval'])} | {_rs(u['iamt'])} |" for u in unreg] + [""]
    itc = pack.gstr3b["itc_elg"]
    names = {"IMPG": "4A(1) Import of goods", "IMPS": "4A(2) Import of services", "ISRC": "4A(3) Inward reverse charge",
             "ISD": "4A(4) From ISD", "OTH": "4A(5) All other ITC"}
    lines += ["**4 Eligible ITC**", "", "| Box | IGST | CGST | SGST | Cess |", "|---|---:|---:|---:|---:|"]
    for r in itc["itc_avl"]:
        lines.append(f"| {names[r['ty']]} | " + " | ".join(_rs(r[h]) for h in HEADS_ORDER) + " |")
    lines.append("| 4B(1) Reversed: Rules 38, 42, 43 and s.17(5) | " + " | ".join(_rs(itc["itc_rev"][0][h]) for h in HEADS_ORDER) + " |")
    lines.append("| **4C Net ITC** | " + " | ".join(f"**{_rs(itc['itc_net'][h])}**" for h in HEADS_ORDER) + " |")
    lines.append("| 4D(2) Ineligible (s.16(4), place of supply) | " + " | ".join(_rs(itc["itc_inelg"][1][h]) for h in HEADS_ORDER) + " |")
    lines.append("")

    so = pack.set_off
    lines += ["## Tax to pay", "", "ITC is used in the legal order (IGST credit first; CGST and SGST never cross). Reverse-charge tax must be paid in cash.", "",
              "| Head | Payable (forward charge) | Paid by ITC | Reverse charge (cash) | **Cash to pay** |", "|---|---:|---:|---:|---:|"]
    for h in HEADS_ORDER:
        by_itc = sum((v for (src, dst), v in so.used.items() if dst == h), Decimal(0))
        lines.append(f"| {HEAD_NAMES[h]} | {_rs(so.liability[h])} | {_rs(by_itc)} | {_rs(so.rcm_liability[h])} | **{_rs(so.cash[h])}** |")
    total = sum(so.cash.values(), Decimal(0))
    lines += ["", f"**Total cash: Rs {_rs(total)}**, plus any interest or late fee the portal shows.", ""]
    if any(so.carried_forward.values()):
        lines += ["ITC carried forward: " + ", ".join(f"{HEAD_NAMES[h]} {_rs(v)}" for h, v in so.carried_forward.items() if v), ""]
    if per.quarterly:
        lines += ["QRMP: this is the quarter's GSTR-3B. For the first two months of the quarter you pay by PMT-06 (fixed sum or self-assessment) by the 25th; deduct those payments from the cash above.", ""]

    lines += [_STEPS.format(fp=per.fp, gstin=p.gst.gstin)]
    lines += ["## What this tool is not sure about", ""] + [f"- {u}" for u in gstr1.UNCERTAIN + gstr3b.UNCERTAIN] + [""]
    return "\n".join(lines)


_STEPS = """## How to file

You need: the GST portal login, the authorised signatory's mobile for EVC (or a DSC), and these files.

**GSTR-1** (`GSTR1_{gstin}_{fp}.json`)

1. Log in at https://www.gst.gov.in, go to Services > Returns > Returns Dashboard, pick the financial year and period, and click Search.
2. On the GSTR-1 tile click **Prepare Offline**, then **Upload**, choose the JSON file and upload it.
3. Wait for the status to show "Processed". If it shows "Processed with error", click **Generate error report**, download it, fix the rows in your CSV and run this tool again.
4. Go back and click **Prepare Online** on GSTR-1. Check each table's totals against the summary above.
5. Click **Generate GSTR-1 Summary**, preview the draft, tick the declaration, and **File** with EVC or DSC. GSTR-1 cannot be revised after filing; mistakes are fixed through amendments next period.

**GSTR-3B**

1. Wait until GSTR-1 is filed and GSTR-2B for the period is generated (usually the 14th).
2. Open GSTR-3B. The portal pre-fills Table 3 from GSTR-1 and Table 4 from GSTR-2B. Compare every box with the worksheet above. Your ITC cannot exceed GSTR-2B. Some pre-filled boxes (Table 3.2 from April 2025) can no longer be edited in GSTR-3B; correct them through GSTR-1A instead.
3. Either type the values in, or use **Prepare Offline > Upload** with `GSTR3B_{gstin}_{fp}.json` (see the note on this below), then **Save GSTR-3B**.
4. Click **Proceed to payment**. Create a challan for the cash shown above if your cash ledger is short, pay by net banking / UPI, and come back.
5. Offset the liability, tick the declaration, and **File** with EVC or DSC.
"""
