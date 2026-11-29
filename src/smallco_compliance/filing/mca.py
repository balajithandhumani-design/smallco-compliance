"""Data packs for MCA annual filings: AOC-4, MGT-7 / MGT-7A and DIR-3 KYC.

MCA V3 forms are web forms filled on the MCA portal, and there is no public API to submit them. So
this module does the part a CA's staff usually does: collect the numbers and facts each form asks
for, check them against each other and against the law, and lay them out section by section so the
company (or its professional) can fill the form in one sitting. Each pack is a JSON file (for other
tools) plus a Markdown checklist.

Input is a company records file (TOML) next to the profile; see examples/opc_records.toml.
Section names follow the forms as we understand them; the V3 web form's own labels may differ
slightly. Anything we are not sure of is listed under UNCERTAIN.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..fy import FinancialYear
from ..profile import CompanyProfile, EntityType
from ..schedule import Calendar

UNCERTAIN = {
    "aoc4": [
        "Whether AOC-4 for an OPC / small company needs certification by a practising CA, CS or CMA. The "
        "e-form has had a certification section; check the current V3 form.",
        "Section labels are our own grouping of the Schedule III line items; the V3 form's labels may differ.",
    ],
    "mgt7a": [
        "Board meeting rule for OPCs and small companies (s.173(5)) is checked within the FY only; meetings in "
        "the previous or next calendar half-year are not visible to this check.",
        "Section labels follow the MGT-7A form as we understand it; the V3 form may group them differently.",
    ],
    "dir3kyc": [
        "From 31 March 2026 KYC is once every three FYs (G.S.R. 943(E)). Whether the short web form "
        "(DIR-3 KYC-WEB) or the full e-form applies in each case under the new rule is not yet clear "
        "from secondary sources.",
    ],
}

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
CIN_RE = re.compile(r"^[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}$")
TOLERANCE = Decimal("1")

# Schedule III (Division I) condensed balance sheet and P&L line items, in form order.
EQUITY_AND_LIABILITIES = {
    "share_capital": "Share capital",
    "reserves_and_surplus": "Reserves and surplus",
    "share_application_money_pending": "Share application money pending allotment",
    "long_term_borrowings": "Long-term borrowings",
    "deferred_tax_liabilities_net": "Deferred tax liabilities (net)",
    "other_long_term_liabilities": "Other long-term liabilities",
    "long_term_provisions": "Long-term provisions",
    "short_term_borrowings": "Short-term borrowings",
    "trade_payables": "Trade payables",
    "other_current_liabilities": "Other current liabilities",
    "short_term_provisions": "Short-term provisions",
}
ASSETS = {
    "property_plant_equipment": "Property, plant and equipment",
    "intangible_assets": "Intangible assets",
    "capital_work_in_progress": "Capital work-in-progress",
    "non_current_investments": "Non-current investments",
    "deferred_tax_assets_net": "Deferred tax assets (net)",
    "long_term_loans_and_advances": "Long-term loans and advances",
    "other_non_current_assets": "Other non-current assets",
    "current_investments": "Current investments",
    "inventories": "Inventories",
    "trade_receivables": "Trade receivables",
    "cash_and_cash_equivalents": "Cash and cash equivalents",
    "short_term_loans_and_advances": "Short-term loans and advances",
    "other_current_assets": "Other current assets",
}
INCOME = {"revenue_from_operations": "Revenue from operations", "other_income": "Other income"}
EXPENSES = {
    "cost_of_materials_consumed": "Cost of materials consumed",
    "purchases_of_stock_in_trade": "Purchases of stock-in-trade",
    "changes_in_inventories": "Changes in inventories",
    "employee_benefits_expense": "Employee benefits expense",
    "finance_costs": "Finance costs",
    "depreciation_and_amortisation": "Depreciation and amortisation",
    "other_expenses": "Other expenses",
}
TAX = {"current_tax": "Current tax", "deferred_tax": "Deferred tax"}
ALL_KEYS = {**EQUITY_AND_LIABILITIES, **ASSETS, **INCOME, **EXPENSES, "exceptional_items": "Exceptional items", **TAX}


# ---- records -------------------------------------------------------------

@dataclass
class Records:
    raw: dict[str, Any]

    @classmethod
    def load(cls, path: str | Path) -> "Records":
        with open(path, "rb") as f:
            return cls(tomllib.load(f))

    def get(self, key: str, default: Any = None) -> Any:
        return self.raw.get(key, default)

    @property
    def directors(self) -> list[dict[str, Any]]:
        return self.raw.get("directors", [])

    @property
    def members(self) -> list[dict[str, Any]]:
        return self.raw.get("members", [])

    @property
    def meetings(self) -> list[dict[str, Any]]:
        return self.raw.get("meetings", [])

    def financials(self, fy_label: str) -> dict[str, Decimal] | None:
        f = self.raw.get("financials", {}).get(fy_label)
        if f is None:
            return None
        return {k: Decimal(str(f.get(k, 0))) for k in ALL_KEYS}


@dataclass
class Pack:
    form: str
    fy: str
    data: dict[str, Any]
    checklist: list[str]
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    due: list[tuple[str, date]] = field(default_factory=list)
    uncertain: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "form": self.form, "fy": self.fy,
            "due": [{"form": f, "due_date": d.isoformat()} for f, d in self.due],
            "errors": self.errors, "warnings": self.warnings, "data": _jsonable(self.data),
            "checklist": self.checklist, "uncertain": self.uncertain,
        }


def _jsonable(x: Any) -> Any:
    if isinstance(x, Decimal):
        return int(x) if x == x.to_integral_value() else float(x)
    if isinstance(x, date):
        return x.isoformat()
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_jsonable(v) for v in x]
    return x


def _fy(label: str) -> FinancialYear:
    return FinancialYear.standard(FinancialYear.parse_label(label))


def _due(profile: CompanyProfile, fy: FinancialYear, rule_ids: set[str]) -> list[tuple[str, date]]:
    out = []
    for d in Calendar(profile).deadlines(fy.end, fy.end + timedelta(days=460)):
        if d.rule.id in rule_ids and d.period == f"FY {fy.label}":
            out.append((d.rule.form, d.due_date))
    return out


def _company_details(profile: CompanyProfile, rec: Records, errors: list[str]) -> dict[str, Any]:
    cin = (rec.get("cin") or "").upper()
    if not cin:
        errors.append("cin is missing from the records file")
    elif not CIN_RE.match(cin):
        errors.append(f"CIN {cin} is not in the 21-character CIN format")
    elif profile.entity_type is EntityType.OPC and cin[12:15] != "OPC":
        errors.append(f"CIN {cin} does not have the OPC marker, but the profile says OPC")
    pan = (rec.get("pan") or "").upper()
    if pan and not PAN_RE.match(pan):
        errors.append(f"company PAN {pan} is not a valid PAN")
    return {
        "cin": cin, "name": profile.name, "pan": pan,
        "registered_office": rec.get("registered_office", ""), "email": rec.get("email", ""),
        "incorporation_date": profile.incorporation_date, "entity_type": profile.entity_type.value,
        "small_company": profile.is_small_company,
    }


# ---- AOC-4 ---------------------------------------------------------------

def aoc4(profile: CompanyProfile, rec: Records, fy_label: str) -> Pack:
    fy = _fy(fy_label)
    errors: list[str] = []
    warnings: list[str] = []
    company = _company_details(profile, rec, errors)
    cur = rec.financials(fy_label)
    prev = rec.financials(f"{fy.start_year - 1}-{str(fy.start_year)[-2:]}")
    if cur is None:
        errors.append(f"[financials.\"{fy_label}\"] is missing from the records file")
        cur = {k: Decimal(0) for k in ALL_KEYS}

    def totals(f: dict[str, Decimal]) -> dict[str, Decimal]:
        el = sum((f[k] for k in EQUITY_AND_LIABILITIES), Decimal(0))
        assets = sum((f[k] for k in ASSETS), Decimal(0))
        income = sum((f[k] for k in INCOME), Decimal(0))
        expenses = sum((f[k] for k in EXPENSES), Decimal(0))
        pbt = income - expenses - f["exceptional_items"]
        pat = pbt - f["current_tax"] - f["deferred_tax"]
        return {"equity_and_liabilities": el, "assets": assets, "total_income": income,
                "total_expenses": expenses, "profit_before_tax": pbt, "profit_after_tax": pat,
                "net_worth": f["share_capital"] + f["reserves_and_surplus"]}

    t = totals(cur)
    if abs(t["equity_and_liabilities"] - t["assets"]) > TOLERANCE:
        errors.append(f"balance sheet does not balance: equity and liabilities {t['equity_and_liabilities']:,} vs assets {t['assets']:,}")
    sc = rec.get("share_capital", {})
    if sc.get("issued_shares") and sc.get("face_value_inr"):
        paid_up = Decimal(sc["issued_shares"]) * Decimal(str(sc["face_value_inr"]))
        if abs(paid_up - cur["share_capital"]) > TOLERANCE:
            warnings.append(f"share capital in the balance sheet ({cur['share_capital']:,}) differs from issued shares x face value ({paid_up:,})")
    rev = cur["revenue_from_operations"]
    if profile.turnover_inr and rev and abs(rev - profile.turnover_inr) > Decimal("0.1") * rev:
        warnings.append(f"revenue from operations ({rev:,}) differs from profile turnover_inr ({profile.turnover_inr:,}) by over 10%; update one of them")
    if cur["cash_and_cash_equivalents"] < 0:
        errors.append("cash and cash equivalents cannot be negative; show an overdraft as a short-term borrowing")
    if t["net_worth"] < 0:
        warnings.append("net worth is negative; the auditor's report and board's report will need to address going concern")
    if rev >= Decimal(1_000_000_000) or cur["share_capital"] >= Decimal(50_000_000):
        warnings.append("turnover >= Rs 100 crore or paid-up capital >= Rs 5 crore: you may need AOC-4 XBRL instead of AOC-4")

    auditor = rec.get("auditor") or {}
    if not auditor.get("name"):
        errors.append("[auditor] is missing: every company's accounts must be audited (s.139) before AOC-4")
    opc = profile.entity_type is EntityType.OPC
    small = profile.is_small_company
    if opc and len(rec.directors) == 1:
        signatory = f"{rec.directors[0].get('name', 'the sole director')} (sole director signs the financial statements, s.134(1))"
    else:
        signatory = "two directors, or one director and the CEO/CFO/CS where appointed (s.134(1))"

    data = {
        "company": company,
        "financial_year": {"from": fy.start, "to": fy.end, "label": fy.label},
        "balance_sheet": {
            "equity_and_liabilities": {lbl: cur[k] for k, lbl in EQUITY_AND_LIABILITIES.items()},
            "assets": {lbl: cur[k] for k, lbl in ASSETS.items()},
        },
        "profit_and_loss": {
            **{lbl: cur[k] for k, lbl in INCOME.items()},
            **{lbl: cur[k] for k, lbl in EXPENSES.items()},
            "Exceptional items": cur["exceptional_items"],
            **{lbl: cur[k] for k, lbl in TAX.items()},
        },
        "totals": t,
        "previous_year_totals": totals(prev) if prev else None,
        "auditor": auditor,
        "signatory": signatory,
        "cash_flow_statement_required": not (opc or small),
    }
    if prev is None:
        warnings.append("no previous-year financials in the records file; the form asks for comparative figures")

    attach = ["Audited financial statements (balance sheet, P&L, notes), signed and dated",
              "Auditor's report, with CARO 2020 annexure unless exempt (OPCs and small companies are exempt)",
              "Board's report (s.134); OPCs and small companies may file the abridged version (Rule 8A)"]
    if not (opc or small):
        attach.insert(1, "Cash flow statement")
    else:
        attach.append("No cash flow statement needed (s.2(40) proviso for OPC / small company)")
    if not opc:
        attach.append("Notice and minutes reference of the AGM that adopted the accounts")
    checklist = [
        *attach,
        f"Signatory: {signatory}; DSC registered on the MCA portal and valid",
        "Auditor's details: name, firm registration number, membership number, SRN of ADT-1",
        "Pay the filing fee (by authorised capital slab) on the MCA portal; late filing costs Rs 100 per day",
    ]
    rule_ids = {"aoc-4-opc"} if opc else {"aoc-4"}
    return Pack("AOC-4", fy_label, data, checklist, errors, warnings, _due(profile, fy, rule_ids), UNCERTAIN["aoc4"])


# ---- MGT-7 / MGT-7A ------------------------------------------------------

def mgt7a(profile: CompanyProfile, rec: Records, fy_label: str) -> Pack:
    fy = _fy(fy_label)
    errors: list[str] = []
    warnings: list[str] = []
    opc = profile.entity_type is EntityType.OPC
    form = "MGT-7A" if (opc or profile.is_small_company) else "MGT-7"
    if form == "MGT-7":
        warnings.append("this company is not an OPC or small company, so the full MGT-7 applies; the data below still covers most of it")
    company = _company_details(profile, rec, errors)

    sc = rec.get("share_capital", {})
    issued = int(sc.get("issued_shares", 0))
    face = Decimal(str(sc.get("face_value_inr", 0)))
    held = sum(int(m.get("shares", 0)) for m in rec.members)
    if issued and held != issued:
        errors.append(f"members hold {held:,} shares but {issued:,} are issued")
    if sc.get("authorised_inr") and issued * face > Decimal(sc["authorised_inr"]):
        errors.append("paid-up capital exceeds authorised capital")
    for m in rec.members:
        if m.get("pan") and not PAN_RE.match(m["pan"].upper()):
            errors.append(f"member {m.get('name')}: PAN {m['pan']} is not valid")

    if opc:
        if len(rec.members) != 1:
            errors.append(f"an OPC has exactly one member; records list {len(rec.members)}")
        if not (rec.get("nominee") or {}).get("name"):
            errors.append("an OPC must have a nominee (s.3(1)); add [nominee] to the records file")
    elif profile.entity_type is EntityType.PRIVATE_LIMITED and not 2 <= len(rec.members) <= 200:
        errors.append(f"a private company needs 2 to 200 members; records list {len(rec.members)}")

    min_dirs = 1 if opc else 2 if profile.entity_type is EntityType.PRIVATE_LIMITED else 3
    if len(rec.directors) < min_dirs:
        errors.append(f"at least {min_dirs} director(s) required; records list {len(rec.directors)}")
    for d in rec.directors:
        din = str(d.get("din", ""))
        if not re.fullmatch(r"\d{8}", din):
            errors.append(f"director {d.get('name')}: DIN {din!r} must be 8 digits")
    if not opc and not any(d.get("resident_in_india", True) for d in rec.directors):
        errors.append("at least one director must be resident in India (s.149(3))")

    board = sorted(m["date"] for m in rec.meetings if m.get("type") == "board" and fy.start <= m["date"] <= fy.end)
    warnings += _board_meeting_checks(profile, rec, board, fy)
    agm = profile.agm_dates.get(fy_label)
    if not opc and agm is None:
        warnings.append(f"no AGM date for FY {fy_label} in the profile's [agm_dates]; the form asks for it")

    fin = rec.financials(fy_label)
    data = {
        "company": company,
        "financial_year": {"from": fy.start, "to": fy.end, "label": fy.label},
        "principal_business_activity": rec.get("principal_activity", {}),
        "share_capital": {"authorised_inr": sc.get("authorised_inr"), "face_value_inr": face,
                           "issued_subscribed_paid_up_shares": issued, "paid_up_inr": issued * face},
        "turnover_and_net_worth": {
            "turnover": fin["revenue_from_operations"] if fin else None,
            "net_worth": (fin["share_capital"] + fin["reserves_and_surplus"]) if fin else None,
        },
        "members": [{k: m.get(k) for k in ("name", "pan", "shares", "category")} for m in rec.members],
        "number_of_members": len(rec.members),
        "nominee": rec.get("nominee") if opc else None,
        "directors": [{k: d.get(k) for k in ("name", "din", "designation", "appointed_on", "ceased_on")} for d in rec.directors],
        "meetings": {"board": board, "agm": agm if not opc else "not applicable (OPC, s.96)"},
        "penalties_and_compounding": rec.get("penalties", "none"),
    }
    if not fin:
        warnings.append(f"no [financials.\"{fy_label}\"]: turnover and net worth are left blank")

    checklist = [
        "Register of members and share certificates match the member list above",
        "Board meeting minutes for each date above" + (" (not needed for an OPC with one director, s.173(5))" if opc and len(rec.directors) == 1 else ""),
        "Signed by a director (MGT-7A); no PCS certification needed for MGT-7A",
        "Director's DSC registered and valid",
        "Confirm there were no penalties, compounding or changes in directors not listed",
    ]
    rule_ids = {"mgt-7a-opc"} if opc else {"mgt-7a", "mgt-7"}
    return Pack(form, fy_label, data, checklist, errors, warnings, _due(profile, fy, rule_ids), UNCERTAIN["mgt7a"])


def _board_meeting_checks(profile: CompanyProfile, rec: Records, board: list[date], fy: FinancialYear) -> list[str]:
    out: list[str] = []
    opc = profile.entity_type is EntityType.OPC
    if opc and len(rec.directors) == 1:
        return out  # s.173(5): not applicable to an OPC with only one director
    if opc or profile.is_small_company or profile.entity_type is EntityType.SECTION8:
        # At least one meeting in each half of a calendar year, at least 90 days apart.
        if not any(date(fy.start_year, 7, 1) <= d <= date(fy.start_year, 12, 31) for d in board):
            out.append(f"no board meeting between 1 Jul and 31 Dec {fy.start_year} (s.173(5) needs one each calendar half-year)")
        gaps = [(b - a).days for a, b in zip(board, board[1:])]
        if gaps and max(gaps) < 90:
            out.append("board meetings are all less than 90 days apart; s.173(5) needs a gap of at least 90 days between the half-yearly meetings")
    else:
        if len(board) < 4:
            out.append(f"only {len(board)} board meeting(s) in the FY; s.173(1) needs at least four")
        gaps = [(b - a).days for a, b in zip(board, board[1:])]
        if any(g > 120 for g in gaps):
            out.append("a gap of more than 120 days between board meetings (s.173(1))")
    return out


# ---- DIR-3 KYC -----------------------------------------------------------

def dir3kyc(profile: CompanyProfile, rec: Records, today: date) -> Pack:
    errors: list[str] = []
    warnings: list[str] = []
    people = []
    for d in rec.directors:
        if d.get("ceased_on"):
            continue
        last = d.get("kyc_last_fy") or profile.dir3_kyc_last_fy
        if last:
            due = date(FinancialYear.parse_label(last) + 3, 6, 30)
        else:
            due = None
            warnings.append(f"{d.get('name')}: kyc_last_fy not set, so the due date is unknown")
        din = str(d.get("din", ""))
        if not re.fullmatch(r"\d{8}", din):
            errors.append(f"{d.get('name')}: DIN {din!r} must be 8 digits")
        pan = (d.get("pan") or "").upper()
        if pan and not PAN_RE.match(pan):
            errors.append(f"{d.get('name')}: PAN {pan} is not valid")
        dsc = d.get("dsc_valid_until")
        if dsc and due and dsc < due:
            warnings.append(f"{d.get('name')}: DSC expires {dsc}, before the KYC due date {due}; renew it first")
        status = "unknown" if due is None else ("overdue" if due < today else "due within 90 days" if (due - today).days <= 90 else "not yet due")
        people.append({"name": d.get("name"), "din": din, "pan": pan, "last_kyc_fy": last,
                       "next_due": due, "status": status, "dsc_valid_until": dsc})
    checklist = [
        "Each director's own (not shared) mobile number and email, for OTP verification",
        "PAN; Aadhaar (with the same mobile linked); passport for foreign nationals",
        "Current residential address with proof if it changed",
        "Director's own DSC (for the e-form) registered on the MCA portal",
        "Certification by a practising CA/CS/CMA is needed on the full e-form version",
        "A change in mobile, email or address must be updated within 30 days, even between KYC cycles",
        "Late KYC: DIN is deactivated and a Rs 5,000 fee applies to reactivate",
    ]
    return Pack("DIR-3 KYC", "", {"directors": people}, checklist, errors, warnings, [], UNCERTAIN["dir3kyc"])


# ---- output --------------------------------------------------------------

def render_markdown(pack: Pack, company: str) -> str:
    lines = [f"# {pack.form} data pack: {company}" + (f", FY {pack.fy}" if pack.fy else ""), ""]
    lines += ["> Prepared by smallco-compliance from your records file. Check it against your books before filing. Not legal advice.", ""]
    if pack.due:
        lines += ["**Due:** " + "; ".join(f"{f} by {d:%d %b %Y}" for f, d in pack.due), ""]
    if pack.errors:
        lines += ["## Fix these first", ""] + [f"- {e}" for e in pack.errors] + [""]
    if pack.warnings:
        lines += ["## Check these", ""] + [f"- {w}" for w in pack.warnings] + [""]
    lines += ["## Form data", ""]
    lines += _md_data(_jsonable(pack.data))
    lines += ["", "## Before you file", ""] + [f"- [ ] {c}" for c in pack.checklist]
    lines += ["", "## How to file", "", _MCA_STEPS, "", "## What this tool is not sure about", ""] + [f"- {u}" for u in pack.uncertain] + [""]
    return "\n".join(lines)


def _md_data(d: Any, depth: int = 0) -> list[str]:
    out: list[str] = []
    pad = "  " * depth
    if isinstance(d, dict):
        for k, v in d.items():
            name = k.replace("_", " ")
            if isinstance(v, (dict, list)) and v:
                out.append(f"{pad}- **{name}**")
                out += _md_data(v, depth + 1)
            else:
                out.append(f"{pad}- {name}: {_fmt(v)}")
    elif isinstance(d, list):
        for i, v in enumerate(d, 1):
            if isinstance(v, dict):
                out.append(f"{pad}- " + ", ".join(f"{k.replace('_', ' ')}: {_fmt(x)}" for k, x in v.items() if x not in (None, "")))
            else:
                out.append(f"{pad}- {_fmt(v)}")
    return out


def _fmt(v: Any) -> str:
    if v is None or v == "":
        return "-"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{v:,}"
    return str(v)


_MCA_STEPS = """1. Log in at https://www.mca.gov.in with the company's or the director's V3 user ID (business user).
2. Go to MCA Services > Company e-Filing (for DIR-3 KYC: MCA Services > DIN Services), open the form and enter the CIN (or DIN).
3. Fill each section from the data above. Upload the attachments from the checklist as PDF.
4. Affix the signatories' DSCs, submit, and pay the fee shown. Keep the SRN and the challan.
5. Track status under My Applications. If the form is marked for resubmission, correct and resubmit within the time allowed."""
