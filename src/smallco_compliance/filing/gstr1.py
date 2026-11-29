"""Build GSTR-1 JSON in the layout the GST portal accepts under 'Prepare Offline > Upload'.

GSTN has not published an official schema for this file. The layout here follows the keys the
GSTR-1 offline tool writes (and that the GSTN API uses), as documented by accounting software
vendors. Points we are not sure of are listed in UNCERTAIN and in docs/filing-gst.md; please check a
generated file with the portal's own upload error report before filing.

Tables produced: 4 (b2b), 5 (b2cl), 6A (exp), 7 (b2cs), 8 (nil), 9B (cdnr), 12 (hsn, split into
B2B and B2C from May 2025) and 13 (doc_issue). Not produced: amendments (9A, 10, 11B, 9C), advances
(11A/11B), cdnur (credit notes to unregistered inter-state B2CL / export customers), and supplies
through e-commerce operators (Table 14 / 15).
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from ..data import load_data
from .ledger import ZERO, Document, Issue, Line, Register, money
from .periods import ReturnPeriod

UNCERTAIN = [
    "JSON 'version' string (set in data/gst_codes.toml); the portal has accepted other values, but check.",
    "Whether export lines belong in hsn_b2c (we put them there) or hsn_b2b.",
    "doc_issue numbering: doc_num 1 = outward invoices, 4 = debit notes, 5 = credit notes.",
    "Credit notes to unregistered customers are netted into B2CS; for B2CL or export invoices they belong in CDNUR, which is not generated yet.",
]


def _n(x: Decimal) -> float | int:
    """JSON number: whole rupees as int, else 2 decimals."""
    x = money(x)
    return int(x) if x == x.to_integral_value() else float(x)


def _rate(r: Decimal) -> float | int:
    return int(r) if r == r.to_integral_value() else float(r)


def _date(d) -> str:
    return d.strftime("%d-%m-%Y")


def _items(lines: list[Line], with_split: bool = True) -> list[dict[str, Any]]:
    """Aggregate a document's taxable lines by rate into portal 'itms'."""
    by_rate: dict[Decimal, dict[str, Decimal]] = {}
    for ln in lines:
        if ln.supply_type not in {"taxable", "export", "sez"}:
            continue
        t = by_rate.setdefault(ln.rate, defaultdict(lambda: ZERO))
        t["txval"] += ln.taxable_value
        t["iamt"] += ln.igst
        t["camt"] += ln.cgst
        t["samt"] += ln.sgst
        t["csamt"] += ln.cess
    out = []
    for num, (rt, t) in enumerate(sorted(by_rate.items()), start=1):
        det: dict[str, Any] = {"txval": _n(t["txval"]), "rt": _rate(rt), "iamt": _n(t["iamt"])}
        if with_split:
            det["camt"] = _n(t["camt"])
            det["samt"] = _n(t["samt"])
        det["csamt"] = _n(t["csamt"])
        out.append({"num": num, "itm_det": det})
    return out


def _has_taxable(doc: Document) -> bool:
    return any(ln.supply_type in {"taxable", "export", "sez"} for ln in doc.lines)


def build_gstr1(gstin: str, period: ReturnPeriod, sales: Register) -> tuple[dict[str, Any], dict[str, Any], list[Issue]]:
    """Return (portal JSON, human summary, issues)."""
    issues: list[Issue] = []
    returns = load_data("gst_codes")["returns"]
    b2cl_min = Decimal(returns["b2cl_min_invoice_value"])
    home = gstin[:2]

    docs = sales.in_period(period.start, period.end)
    outside = len(sales.documents) - len(docs)
    if outside:
        issues.append(Issue("warning", f"{outside} document(s) dated outside {period.label} were left out"))
    live = [d for d in docs if not d.cancelled]

    b2b: dict[str, list] = defaultdict(list)
    b2cl: dict[str, list] = defaultdict(list)
    exp: dict[str, list] = defaultdict(list)
    cdnr: dict[str, list] = defaultdict(list)
    b2cs: dict[tuple, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    nil: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    hsn: dict[str, dict[tuple, dict[str, Decimal]]] = {"b2b": {}, "b2c": {}}

    for doc in live:
        f = doc.first
        # Table 8: nil rated, exempt and non-GST lines, by inter/intra and registered/unregistered.
        for ln in doc.lines:
            if ln.supply_type in {"nil", "exempt", "non_gst"}:
                key = ("INTRB2B" if ln.inter else "INTRAB2B") if ln.registered else ("INTRB2C" if ln.inter else "INTRAB2C")
                col = {"nil": "nil_amt", "exempt": "expt_amt", "non_gst": "ngsup_amt"}[ln.supply_type]
                nil[key][col] += ln.sign * ln.taxable_value
        # Table 12: HSN summary of all outward supplies, net of notes.
        for ln in doc.lines:
            if ln.supply_type == "non_gst":
                continue
            bucket = hsn["b2b" if ln.registered and ln.supply_type != "export" else "b2c"]
            t = bucket.setdefault((ln.hsn, ln.uqc, ln.rate), defaultdict(lambda: ZERO))
            if not t.get("desc"):
                t["desc"] = ln.description  # type: ignore[assignment]
            for k, v in (("qty", ln.quantity), ("txval", ln.taxable_value), ("iamt", ln.igst),
                         ("camt", ln.cgst), ("samt", ln.sgst), ("csamt", ln.cess)):
                t[k] += ln.sign * v

        if not _has_taxable(doc):
            continue

        if doc.doc_type in {"credit_note", "debit_note"}:
            if f.registered:
                cdnr[f.party_gstin].append({
                    "ntty": "C" if doc.doc_type == "credit_note" else "D",
                    "nt_num": doc.number, "nt_dt": _date(doc.date), "val": _n(doc.value),
                    "pos": f.pos, "rchrg": "Y" if f.reverse_charge else "N", "inv_typ": f.invoice_type,
                    "itms": _items(doc.lines),
                })
                continue
            if f.supply_type == "export" or (f.inter and doc.value > b2cl_min):
                issues.append(Issue("warning", f"{doc.number}: note to an unregistered customer on an export or large inter-state invoice belongs in CDNUR (Table 9B), which is not generated yet; add it on the portal", "sales", f.row))
                continue
            # Small B2C notes are netted into Table 7.
            _add_b2cs(b2cs, doc, home)
            continue

        if f.supply_type == "export":
            inv = {"inum": doc.number, "idt": _date(doc.date), "val": _n(doc.value), "itms": [i["itm_det"] for i in _items(doc.lines, with_split=False)]}
            if f.shipping_bill_no:
                inv.update(sbnum=f.shipping_bill_no, sbpcode=f.port_code,
                           sbdt=_date(f.shipping_bill_date) if f.shipping_bill_date else "")
            exp[f.export_type].append(inv)
        elif f.registered:
            b2b[f.party_gstin].append({
                "inum": doc.number, "idt": _date(doc.date), "val": _n(doc.value), "pos": f.pos,
                "rchrg": "Y" if f.reverse_charge else "N", "inv_typ": f.invoice_type,
                "itms": _items(doc.lines),
            })
        elif f.inter and doc.value > b2cl_min:
            b2cl[f.pos].append({
                "inum": doc.number, "idt": _date(doc.date), "val": _n(doc.value),
                "itms": _items(doc.lines, with_split=False),
            })
        else:
            _add_b2cs(b2cs, doc, home)

    out: dict[str, Any] = {"gstin": gstin, "fp": period.fp, "version": returns["gstr1_json_version"], "hash": "hash"}
    if b2b:
        out["b2b"] = [{"ctin": c, "inv": invs} for c, invs in sorted(b2b.items())]
    if b2cl:
        out["b2cl"] = [{"pos": p, "inv": invs} for p, invs in sorted(b2cl.items())]
    if b2cs:
        rows = []
        for (sply, pos, rt), t in sorted(b2cs.items()):
            row: dict[str, Any] = {"sply_ty": sply, "pos": pos, "typ": "OE", "txval": _n(t["txval"]), "rt": _rate(rt)}
            if sply == "INTER":
                row["iamt"] = _n(t["iamt"])
            else:
                row["camt"] = _n(t["camt"])
                row["samt"] = _n(t["samt"])
            row["csamt"] = _n(t["csamt"])
            rows.append(row)
        out["b2cs"] = rows
    if exp:
        out["exp"] = [{"exp_typ": k, "inv": v} for k, v in sorted(exp.items())]
    if cdnr:
        out["cdnr"] = [{"ctin": c, "nt": n} for c, n in sorted(cdnr.items())]
    if nil:
        out["nil"] = {"inv": [
            {"sply_ty": k, "expt_amt": _n(nil[k]["expt_amt"]), "nil_amt": _n(nil[k]["nil_amt"]), "ngsup_amt": _n(nil[k]["ngsup_amt"])}
            for k in ("INTRB2B", "INTRAB2B", "INTRB2C", "INTRAB2C") if k in nil
        ]}
    out["hsn"] = {f"hsn_{k}": _hsn_rows(v) for k, v in hsn.items()}
    out["doc_issue"] = _doc_issue(docs)

    summary = _summary(out, live)
    return out, summary, issues


def _add_b2cs(b2cs, doc: Document, home: str) -> None:
    for ln in doc.lines:
        if ln.supply_type != "taxable":
            continue
        t = b2cs[("INTER" if ln.inter else "INTRA", ln.pos or home, ln.rate)]
        for k, v in (("txval", ln.taxable_value), ("iamt", ln.igst), ("camt", ln.cgst), ("samt", ln.sgst), ("csamt", ln.cess)):
            t[k] += ln.sign * v


def _hsn_rows(bucket: dict) -> list[dict[str, Any]]:
    rows = []
    for num, ((code, uqc, rt), t) in enumerate(sorted(bucket.items()), start=1):
        # hsn_sc first: some validators reject the file otherwise.
        rows.append({
            "hsn_sc": code, "num": num, "desc": t.get("desc") or "", "uqc": uqc,
            "qty": _n(t["qty"]), "rt": _rate(rt), "txval": _n(t["txval"]), "iamt": _n(t["iamt"]),
            "camt": _n(t["camt"]), "samt": _n(t["samt"]), "csamt": _n(t["csamt"]),
        })
    return rows


def _doc_issue(docs: list[Document]) -> dict[str, Any]:
    """Table 13. Assumes one number series per document type."""
    det = []
    for doc_num, kind in ((1, "invoice"), (4, "debit_note"), (5, "credit_note")):
        series = sorted((d for d in docs if d.doc_type == kind), key=lambda d: (d.date, d.number))
        if not series:
            continue
        cancelled = sum(1 for d in series if d.cancelled)
        det.append({"doc_num": doc_num, "docs": [{
            "num": 1, "from": series[0].number, "to": series[-1].number, "totnum": len(series),
            "cancel": cancelled, "net_issue": len(series) - cancelled,
        }]})
    return {"doc_det": det}


def _summary(out: dict[str, Any], live: list[Document]) -> dict[str, Any]:
    def total(rows, key="txval"):
        return sum(Decimal(str(r.get(key, 0))) for r in rows)

    def itms_total(groups, inv_key, key="txval"):
        s = ZERO
        for g in groups:
            for inv in g[inv_key]:
                for it in inv["itms"]:
                    det = it.get("itm_det", it)
                    s += Decimal(str(det.get(key, 0)))
        return s

    return {
        "documents": len(live),
        "b2b_invoices": sum(len(g["inv"]) for g in out.get("b2b", [])),
        "b2b_taxable": itms_total(out.get("b2b", []), "inv"),
        "b2cl_invoices": sum(len(g["inv"]) for g in out.get("b2cl", [])),
        "b2cl_taxable": itms_total(out.get("b2cl", []), "inv"),
        "b2cs_taxable": total(out.get("b2cs", [])),
        "export_invoices": sum(len(g["inv"]) for g in out.get("exp", [])),
        "export_taxable": itms_total(out.get("exp", []), "inv"),
        "notes": sum(len(g["nt"]) for g in out.get("cdnr", [])),
        "hsn_b2b_taxable": total(out["hsn"]["hsn_b2b"]),
        "hsn_b2c_taxable": total(out["hsn"]["hsn_b2c"]),
    }
