"""Compute GSTR-3B from the sales and purchase registers, and the cash needed to pay it.

The output has two forms:

* a table-by-table worksheet (what to type, or check, in each box of GSTR-3B on the portal), and
* JSON in the GSTN API layout for GSTR-3B (sup_details, inter_sup, itc_elg, inward_sup).

The portal now pre-fills GSTR-3B from your GSTR-1 and from GSTR-2B, so the most useful job of this
module is to tell you what the numbers *should* be, so you can spot a difference before you file.
ITC claimed in Table 4 must not exceed what your suppliers reported in GSTR-2B; this tool does not
read GSTR-2B yet, so reconcile it by hand.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .ledger import ZERO, Issue, Register, money
from .periods import ReturnPeriod

HEADS = ("iamt", "camt", "samt", "csamt")
HEAD_NAMES = {"iamt": "IGST", "camt": "CGST", "samt": "SGST/UTGST", "csamt": "Cess"}

UNCERTAIN = [
    "The portal's 'Prepare Offline > Upload' for GSTR-3B expects the file the GSTR-3B offline utility "
    "makes. We write the GSTN API layout, which we believe matches, but have not confirmed an upload.",
    "Outward supplies on which the recipient pays reverse charge are left out of Table 3.1; report them "
    "as your CA advises.",
    "Blocked credit under s.17(5) is shown in 4A and reversed in 4B(1) (the layout since Notification "
    "14/2022-CT). 'ineligible' purchases (s.16(4), place of supply) go to 4D(2) only.",
]


def _zero() -> dict[str, Decimal]:
    return {h: ZERO for h in HEADS}


def _add(t: dict[str, Decimal], ln, sign: int, txval: bool = True) -> None:
    if txval:
        t["txval"] = t.get("txval", ZERO) + sign * ln.taxable_value
    t["iamt"] += sign * ln.igst
    t["camt"] += sign * ln.cgst
    t["samt"] += sign * ln.sgst
    t["csamt"] += sign * ln.cess


@dataclass
class SetOff:
    """How ITC is used against the tax payable, and the cash balance (s.49, s.49A, Rule 88A)."""

    liability: dict[str, Decimal]      # forward charge tax payable
    rcm_liability: dict[str, Decimal]  # reverse charge: always paid in cash (s.49(4))
    credit: dict[str, Decimal]         # net ITC available
    used: dict[tuple[str, str], Decimal]  # (credit head, liability head) -> amount
    cash: dict[str, Decimal]           # cash payable per head, including reverse charge
    carried_forward: dict[str, Decimal]


def set_off(liability: dict[str, Decimal], credit: dict[str, Decimal], rcm: dict[str, Decimal]) -> SetOff:
    """Use ITC in the legal order, choosing the split that leaves the least cash to pay.

    IGST credit goes first against IGST, then CGST and SGST (Rule 88A lets you pick the split, so it
    goes to whichever head its own credit cannot cover). CGST credit can pay CGST then IGST; SGST
    credit can pay SGST then IGST; never CGST for SGST or the reverse. Cess only pays cess.
    """
    L = {h: max(liability[h], ZERO) for h in HEADS}
    C = {h: max(credit[h], ZERO) for h in HEADS}
    used: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)

    def use(src: str, dst: str, cap: Decimal | None = None) -> None:
        amt = min(C[src], L[dst]) if cap is None else min(C[src], L[dst], max(cap, ZERO))
        if amt > 0:
            C[src] -= amt
            L[dst] -= amt
            used[(src, dst)] += amt

    use("iamt", "iamt")
    # Remaining IGST credit: first to the gap each of CGST and SGST cannot fill with its own credit.
    use("iamt", "camt", L["camt"] - C["camt"])
    use("iamt", "samt", L["samt"] - C["samt"])
    use("iamt", "camt")
    use("iamt", "samt")
    for own in ("camt", "samt"):
        use(own, own)
        use(own, "iamt")
    use("csamt", "csamt")

    cash = {h: money(L[h] + max(rcm[h], ZERO)) for h in HEADS}
    return SetOff(liability, rcm, credit, dict(used), cash, {h: money(C[h]) for h in HEADS})


def build_gstr3b(gstin: str, period: ReturnPeriod, sales: Register, purchases: Register | None) -> tuple[dict[str, Any], dict[str, Any], list[Issue]]:
    issues: list[Issue] = []
    osup = {"txval": ZERO, **_zero()}
    zero_rated = {"txval": ZERO, **_zero()}
    nil_exempt = ZERO
    non_gst = ZERO
    unreg: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"txval": ZERO, "iamt": ZERO})
    rcm_out = ZERO

    for doc in sales.in_period(period.start, period.end):
        if doc.cancelled:
            continue
        for ln in doc.lines:
            s = ln.sign
            if ln.reverse_charge and ln.supply_type == "taxable":
                rcm_out += s * ln.taxable_value
            elif ln.supply_type == "taxable":
                _add(osup, ln, s)
                if ln.inter and not ln.registered:
                    unreg[ln.pos]["txval"] += s * ln.taxable_value
                    unreg[ln.pos]["iamt"] += s * ln.igst
            elif ln.supply_type in {"export", "sez"}:
                _add(zero_rated, ln, s)
            elif ln.supply_type in {"nil", "exempt"}:
                nil_exempt += s * ln.taxable_value
            elif ln.supply_type == "non_gst":
                non_gst += s * ln.taxable_value
    if rcm_out:
        issues.append(Issue("warning", f"Rs {money(rcm_out)} of sales are under reverse charge (recipient pays); they are not in Table 3.1"))

    rcm_in = {"txval": ZERO, **_zero()}
    itc = {k: _zero() for k in ("IMPG", "IMPS", "ISRC", "ISD", "OTH")}
    blocked = _zero()
    ineligible = _zero()
    inward = {"GST": {"inter": ZERO, "intra": ZERO}, "NONGST": {"inter": ZERO, "intra": ZERO}}

    if purchases is not None:
        for doc in purchases.in_period(period.start, period.end):
            for ln in doc.lines:
                s = ln.sign
                if ln.supply_type != "taxable":
                    key = "NONGST" if ln.supply_type == "non_gst" else "GST"
                    inward[key]["inter" if ln.inter else "intra"] += s * ln.taxable_value
                    continue
                if ln.reverse_charge and ln.inward_type != "import_goods":
                    _add(rcm_in, ln, s)
                if ln.itc == "ineligible":
                    _add(ineligible, ln, s, txval=False)
                    continue
                if ln.inward_type == "import_goods":
                    ty = "IMPG"
                elif ln.inward_type == "import_services":
                    ty = "IMPS"
                elif ln.inward_type == "isd":
                    ty = "ISD"
                elif ln.reverse_charge:
                    ty = "ISRC"
                elif ln.registered:
                    ty = "OTH"
                else:
                    continue  # no ITC without a registered supplier
                _add(itc[ty], ln, s, txval=False)
                if ln.itc == "blocked":
                    _add(blocked, ln, s, txval=False)
    else:
        issues.append(Issue("warning", "no purchase register given: GSTR-3B shows no ITC, so all tax is payable in cash"))

    itc_avail = {h: sum((itc[k][h] for k in itc), ZERO) for h in HEADS}
    itc_net = {h: itc_avail[h] - blocked[h] for h in HEADS}

    liability = {h: osup[h] + zero_rated[h] for h in HEADS}
    so = set_off(liability, itc_net, {h: rcm_in[h] for h in HEADS})

    def heads(t, keys=HEADS):
        return {k: _n(t[k]) for k in keys}

    out: dict[str, Any] = {
        "gstin": gstin,
        "ret_period": period.fp,
        "sup_details": {
            "osup_det": {"txval": _n(osup["txval"]), **heads(osup)},
            "osup_zero": {"txval": _n(zero_rated["txval"]), **heads(zero_rated, ("iamt", "csamt"))},
            "osup_nil_exmp": {"txval": _n(nil_exempt)},
            "isup_rev": {"txval": _n(rcm_in["txval"]), **heads(rcm_in)},
            "osup_nongst": {"txval": _n(non_gst)},
        },
        "inter_sup": {
            "unreg_details": [{"pos": p, "txval": _n(t["txval"]), "iamt": _n(t["iamt"])} for p, t in sorted(unreg.items())],
            "comp_details": [],
            "uin_details": [],
        },
        "itc_elg": {
            "itc_avl": [{"ty": k, **heads(itc[k])} for k in ("IMPG", "IMPS", "ISRC", "ISD", "OTH")],
            "itc_rev": [{"ty": "RUL", **heads(blocked)}, {"ty": "OTH", **heads(_zero())}],
            "itc_net": heads(itc_net),
            "itc_inelg": [{"ty": "RUL", **heads(_zero())}, {"ty": "OTH", **heads(ineligible)}],
        },
        "inward_sup": {"isup_details": [
            {"ty": k, "inter": _n(v["inter"]), "intra": _n(v["intra"])} for k, v in inward.items()
        ]},
    }
    return out, {"set_off": so}, issues


def _n(x: Decimal) -> float | int:
    x = money(x)
    return int(x) if x == x.to_integral_value() else float(x)
