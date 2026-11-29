"""Read sales and purchase registers from CSV, fill in taxes and check them.

One CSV row is one line of an invoice (or credit / debit note). Rows with the same document type
and number are one document. Amounts are in rupees; tax columns may be left blank and are then
computed from the rate and the place of supply.

See docs/filing-gst.md for the column list and examples/books/ for sample files.
"""

from __future__ import annotations

import csv
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from ..data import load_data
from .gstin import gstin_errors, state_code

ZERO = Decimal("0")
PAISA = Decimal("0.01")
# Tolerance when checking tax amounts the user typed against rate x value (per line, rupees).
TAX_TOLERANCE = Decimal("1.00")
# Rates used under GST, including the pre-Sept-2025 slabs and special rates.
VALID_RATES = {Decimal(r) for r in ("0", "0.1", "0.25", "1", "1.5", "3", "5", "6", "7.5", "12", "18", "28", "40")}

DOC_TYPES = {"invoice", "credit_note", "debit_note"}
SALE_SUPPLY_TYPES = {"taxable", "nil", "exempt", "non_gst", "export", "sez"}
PURCHASE_SUPPLY_TYPES = {"taxable", "nil", "exempt", "non_gst", "composition"}
ITC_TYPES = {"eligible", "blocked", "ineligible"}
INWARD_TYPES = {"domestic", "import_goods", "import_services", "isd"}


def money(x: Decimal) -> Decimal:
    return x.quantize(PAISA, rounding=ROUND_HALF_UP)


@dataclass
class Issue:
    severity: str  # "error" stops the return being generated; "warning" is for the user to check
    message: str
    file: str = ""
    row: int | None = None

    def __str__(self) -> str:
        where = f"{self.file}:{self.row}: " if self.file and self.row else (f"{self.file}: " if self.file else "")
        return f"{self.severity.upper()}: {where}{self.message}"


@dataclass
class Line:
    """One line of a sales or purchase document, with taxes filled in."""

    row: int
    doc_type: str
    number: str
    date: date
    party_gstin: str | None
    party_name: str
    pos: str | None            # 2-digit place-of-supply code; '96' for exports
    supply_type: str
    taxable_value: Decimal
    rate: Decimal
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO
    reverse_charge: bool = False
    hsn: str = ""
    description: str = ""
    uqc: str = ""
    quantity: Decimal = ZERO
    cancelled: bool = False
    # sales only
    invoice_type: str = "R"    # R regular, SEWP/SEWOP SEZ, DE deemed export
    export_type: str = ""      # WPAY / WOPAY
    shipping_bill_no: str = ""
    shipping_bill_date: date | None = None
    port_code: str = ""
    # purchases only
    itc: str = "eligible"
    inward_type: str = "domestic"
    inter: bool = False        # inter-state supply (IGST) rather than intra-state (CGST + SGST)

    @property
    def sign(self) -> int:
        return -1 if self.doc_type == "credit_note" else 1

    @property
    def tax(self) -> Decimal:
        return self.igst + self.cgst + self.sgst + self.cess

    @property
    def value(self) -> Decimal:
        return self.taxable_value + self.tax

    @property
    def registered(self) -> bool:
        return bool(self.party_gstin)


@dataclass
class Document:
    doc_type: str
    number: str
    lines: list[Line] = field(default_factory=list)

    @property
    def first(self) -> Line:
        return self.lines[0]

    @property
    def date(self) -> date:
        return self.first.date

    @property
    def value(self) -> Decimal:
        return sum((ln.value for ln in self.lines), ZERO)

    @property
    def cancelled(self) -> bool:
        return self.first.cancelled


@dataclass
class Register:
    """A parsed sales or purchase register."""

    kind: str  # "sales" | "purchases"
    documents: list[Document]
    issues: list[Issue]

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    def in_period(self, start: date, end: date) -> list[Document]:
        return [d for d in self.documents if start <= d.date <= end]


# ---- parsing helpers -------------------------------------------------------

def _dec(raw: str | None, issues: list[Issue], name: str, file: str, row: int, default: Decimal | None = ZERO) -> Decimal | None:
    s = (raw or "").strip().replace(",", "").replace("₹", "")
    if s == "":
        return default
    try:
        return Decimal(s)
    except InvalidOperation:
        issues.append(Issue("error", f"{name} {raw!r} is not a number", file, row))
        return default


def _date(raw: str | None, issues: list[Issue], name: str, file: str, row: int, required: bool = True) -> date | None:
    s = (raw or "").strip()
    if not s:
        if required:
            issues.append(Issue("error", f"{name} is empty", file, row))
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    issues.append(Issue("error", f"{name} {raw!r} is not a date (use YYYY-MM-DD or DD-MM-YYYY)", file, row))
    return None


def _yes(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"y", "yes", "true", "1"}


def _choice(raw: str | None, allowed: set[str], default: str, issues: list[Issue], name: str, file: str, row: int) -> str:
    v = (raw or "").strip().lower().replace("-", "_").replace(" ", "_") or default
    if v not in allowed:
        issues.append(Issue("error", f"{name} {raw!r} must be one of {', '.join(sorted(allowed))}", file, row))
        return default
    return v


def _fill_taxes(line: Line, given: dict[str, Decimal | None], inter: bool, issues: list[Issue], file: str) -> None:
    """Compute any missing tax amounts from the rate, and check the ones the user gave."""
    line.inter = inter
    tv, rt = line.taxable_value, line.rate
    if line.supply_type in {"nil", "exempt", "non_gst", "composition"}:
        expected = {"igst": ZERO, "cgst": ZERO, "sgst": ZERO}
    elif line.supply_type in {"export", "sez"} and line.export_type == "WOPAY":
        expected = {"igst": ZERO, "cgst": ZERO, "sgst": ZERO}
    elif inter:
        expected = {"igst": money(tv * rt / 100), "cgst": ZERO, "sgst": ZERO}
    else:
        half = money(tv * rt / 200)
        expected = {"igst": ZERO, "cgst": half, "sgst": half}

    for name, exp in expected.items():
        got = given.get(name)
        if got is None:
            setattr(line, name, exp)
            continue
        setattr(line, name, money(got))
        if abs(got - exp) > TAX_TOLERANCE:
            kind = "inter-state" if inter else "intra-state"
            issues.append(Issue(
                "error",
                f"{name.upper()} {got} does not match {kind} tax at {rt}% on {tv} (expected {exp}). "
                "Check the place of supply, the rate, or the amount.",
                file, line.row,
            ))
    if given.get("cess") is not None:
        line.cess = money(given["cess"])


def _read_rows(path: str | Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            return []
        reader.fieldnames = [h.strip().lower().replace(" ", "_") for h in reader.fieldnames]
        return list(reader)


def _group(lines: list[Line], issues: list[Issue], file: str, by_party: bool = False) -> list[Document]:
    docs: "OrderedDict[tuple[str, str, str], Document]" = OrderedDict()
    for ln in lines:
        # Purchase invoice numbers are only unique per supplier.
        key = (ln.doc_type, (ln.party_gstin or ln.party_name) if by_party else "", ln.number)
        doc = docs.setdefault(key, Document(ln.doc_type, ln.number))
        if doc.lines:
            f = doc.first
            if (ln.date, ln.party_gstin, ln.pos) != (f.date, f.party_gstin, f.pos):
                issues.append(Issue("error", f"{ln.number}: date, party GSTIN or place of supply differs from row {f.row} of the same document", file, ln.row))
        doc.lines.append(ln)
    return list(docs.values())


# ---- sales -----------------------------------------------------------------

def read_sales(path: str | Path, company_gstin: str, turnover_inr: int = 0) -> Register:
    file = Path(path).name
    issues: list[Issue] = []
    home = company_gstin[:2]
    returns = load_data("gst_codes")["returns"]
    min_hsn = returns["hsn_digits_above_5cr"] if turnover_inr > 50_000_000 else returns["hsn_digits_upto_5cr"]
    uqcs = set(load_data("gst_codes")["uqc"]["codes"])
    lines: list[Line] = []
    for i, r in enumerate(_read_rows(path), start=2):
        if not any((v or "").strip() for v in r.values()):
            continue
        number = (r.get("invoice_no") or "").strip()
        if not number:
            issues.append(Issue("error", "invoice_no is empty", file, i))
            continue
        if len(number) > 16:
            issues.append(Issue("error", f"invoice_no {number!r} is longer than 16 characters (GST limit)", file, i))
        d = _date(r.get("invoice_date"), issues, "invoice_date", file, i)
        doc_type = _choice(r.get("doc_type"), DOC_TYPES, "invoice", issues, "doc_type", file, i)
        supply = _choice(r.get("supply_type"), SALE_SUPPLY_TYPES, "taxable", issues, "supply_type", file, i)
        gstin = (r.get("customer_gstin") or "").strip().upper() or None
        if gstin:
            for e in gstin_errors(gstin):
                issues.append(Issue("error", e, file, i))
            if gstin == company_gstin:
                issues.append(Issue("error", "customer GSTIN is your own GSTIN", file, i))
        if supply == "sez" and not gstin:
            issues.append(Issue("error", "SEZ supplies need the SEZ unit's GSTIN", file, i))

        pos_raw = (r.get("place_of_supply") or "").strip()
        if supply == "export":
            pos = "96"
        elif pos_raw:
            pos = state_code(pos_raw)
            if pos is None:
                issues.append(Issue("error", f"place_of_supply {pos_raw!r} is not a state name or code", file, i))
        else:
            pos = gstin[:2] if gstin else home
            if not gstin:
                issues.append(Issue("warning", "place_of_supply empty; assumed your own state (intra-state)", file, i))

        tv = _dec(r.get("taxable_value"), issues, "taxable_value", file, i, None)
        if tv is None:
            issues.append(Issue("error", "taxable_value is empty", file, i))
            tv = ZERO
        rate = _dec(r.get("gst_rate"), issues, "gst_rate", file, i, ZERO)
        if supply in {"nil", "exempt", "non_gst"} and rate:
            issues.append(Issue("error", f"supply_type {supply} must have gst_rate 0", file, i))
        elif rate not in VALID_RATES:
            issues.append(Issue("error", f"gst_rate {rate} is not a GST rate", file, i))

        export_type = (r.get("export_type") or "").strip().upper()
        if supply in {"export", "sez"}:
            if export_type not in {"WPAY", "WOPAY"}:
                issues.append(Issue("error", "export_type must be WPAY (tax paid) or WOPAY (under LUT/bond)", file, i))
                export_type = "WPAY"
            if export_type == "WOPAY" and rate == ZERO:
                issues.append(Issue("warning", "WOPAY line has gst_rate 0; the return needs the rate that would apply (for HSN and refunds)", file, i))

        hsn = (r.get("hsn") or "").strip()
        if not hsn:
            issues.append(Issue("error", "hsn is empty (HSN/SAC is mandatory in Table 12)", file, i))
        elif not hsn.isdigit() or len(hsn) < min_hsn or len(hsn) > 8:
            issues.append(Issue("error", f"hsn {hsn!r} must be {min_hsn} to 8 digits for your turnover", file, i))
        uqc = (r.get("uqc") or "").strip().upper() or ("NA" if hsn.startswith("99") else "")
        if not uqc:
            issues.append(Issue("error", "uqc (unit, e.g. NOS, KGS) is empty", file, i))
        elif uqc not in uqcs:
            issues.append(Issue("warning", f"uqc {uqc!r} is not in the bundled list; check it is a valid GST UQC", file, i))

        invoice_type = "R"
        if supply == "sez":
            invoice_type = "SEWP" if export_type == "WPAY" else "SEWOP"
        elif (r.get("invoice_type") or "").strip().upper() == "DE":
            invoice_type = "DE"

        line = Line(
            row=i, doc_type=doc_type, number=number, date=d or date.min, party_gstin=gstin,
            party_name=(r.get("customer_name") or "").strip(), pos=pos, supply_type=supply,
            taxable_value=money(tv), rate=rate, reverse_charge=_yes(r.get("reverse_charge")),
            hsn=hsn, description=(r.get("description") or "").strip()[:30], uqc=uqc,
            quantity=_dec(r.get("quantity"), issues, "quantity", file, i, ZERO),
            cancelled=(r.get("status") or "").strip().lower() == "cancelled",
            invoice_type=invoice_type, export_type=export_type,
            shipping_bill_no=(r.get("shipping_bill_no") or "").strip(),
            shipping_bill_date=_date(r.get("shipping_bill_date"), issues, "shipping_bill_date", file, i, required=False),
            port_code=(r.get("port_code") or "").strip().upper(),
        )
        inter = supply in {"export", "sez"} or (pos is not None and pos != home)
        given = {k: _dec(r.get(k), issues, k, file, i, None) for k in ("igst", "cgst", "sgst", "cess")}
        if line.reverse_charge:
            # Supplier does not charge tax; the recipient pays it.
            line.inter = inter
            if any(given.get(k) for k in ("igst", "cgst", "sgst")):
                issues.append(Issue("warning", "reverse-charge sale: tax amounts ignored, the recipient pays the tax", file, i))
        else:
            _fill_taxes(line, given, inter, issues, file)
        lines.append(line)
    return Register("sales", _group(lines, issues, file), issues)


# ---- purchases -------------------------------------------------------------

def read_purchases(path: str | Path, company_gstin: str) -> Register:
    file = Path(path).name
    issues: list[Issue] = []
    home = company_gstin[:2]
    lines: list[Line] = []
    for i, r in enumerate(_read_rows(path), start=2):
        if not any((v or "").strip() for v in r.values()):
            continue
        number = (r.get("invoice_no") or "").strip()
        if not number:
            issues.append(Issue("error", "invoice_no is empty", file, i))
            continue
        d = _date(r.get("invoice_date"), issues, "invoice_date", file, i)
        doc_type = _choice(r.get("doc_type"), DOC_TYPES, "invoice", issues, "doc_type", file, i)
        supply = _choice(r.get("supply_type"), PURCHASE_SUPPLY_TYPES, "taxable", issues, "supply_type", file, i)
        inward = _choice(r.get("inward_type"), INWARD_TYPES, "domestic", issues, "inward_type", file, i)
        itc = _choice(r.get("itc"), ITC_TYPES, "eligible", issues, "itc", file, i)
        gstin = (r.get("supplier_gstin") or "").strip().upper() or None
        if gstin:
            for e in gstin_errors(gstin):
                issues.append(Issue("error", e, file, i))
        rcm = _yes(r.get("reverse_charge")) or inward == "import_services"
        if inward == "domestic" and supply == "taxable" and not gstin and not rcm:
            issues.append(Issue("warning", "no supplier GSTIN: ITC is only available on invoices from registered suppliers that appear in GSTR-2B", file, i))

        if inward in {"import_goods", "import_services"}:
            inter = True
        else:
            pos_raw = (r.get("place_of_supply") or "").strip()
            pos = state_code(pos_raw) if pos_raw else None
            if pos_raw and pos is None:
                issues.append(Issue("error", f"place_of_supply {pos_raw!r} is not a state name or code", file, i))
            supplier_state = gstin[:2] if gstin else home
            # Inter-state when the supplier's state differs from the place of supply (usually our state).
            inter = supplier_state != (pos or home)

        tv = _dec(r.get("taxable_value"), issues, "taxable_value", file, i, None)
        if tv is None:
            issues.append(Issue("error", "taxable_value is empty", file, i))
            tv = ZERO
        rate = _dec(r.get("gst_rate"), issues, "gst_rate", file, i, ZERO)
        if rate not in VALID_RATES:
            issues.append(Issue("error", f"gst_rate {rate} is not a GST rate", file, i))

        line = Line(
            row=i, doc_type=doc_type, number=number, date=d or date.min, party_gstin=gstin,
            party_name=(r.get("supplier_name") or "").strip(), pos=None, supply_type=supply,
            taxable_value=money(tv), rate=rate, reverse_charge=rcm, itc=itc, inward_type=inward,
        )
        given = {k: _dec(r.get(k), issues, k, file, i, None) for k in ("igst", "cgst", "sgst", "cess")}
        _fill_taxes(line, given, inter, issues, file)
        lines.append(line)
    return Register("purchases", _group(lines, issues, file, by_party=True), issues)
