import json
from decimal import Decimal
from pathlib import Path

import pytest

from smallco_compliance import CompanyProfile
from smallco_compliance.cli import main
from smallco_compliance.filing import gst_report
from smallco_compliance.filing.gstin import checksum_char, gstin_errors, state_code
from smallco_compliance.filing.gstr3b import HEADS, set_off
from smallco_compliance.filing.ledger import read_sales

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "examples"
HOME = "29AAFCE4242B1ZZ"
HEADER = "invoice_no,invoice_date,doc_type,customer_gstin,customer_name,place_of_supply,supply_type,hsn,uqc,quantity,taxable_value,gst_rate,igst,cgst,sgst,export_type\n"


def _csv(tmp_path, rows, name="sales.csv"):
    p = tmp_path / name
    p.write_text(HEADER + "\n".join(rows) + "\n")
    return p


@pytest.fixture
def pack():
    p = CompanyProfile.load(EX / "pvt_ltd_regular.toml")
    return gst_report.prepare(p, "2026-11", EX / "books/sales_2026-11.csv", EX / "books/purchases_2026-11.csv")


# ---- GSTIN -----------------------------------------------------------------

def test_known_gstin_checksums():
    assert checksum_char("27AAPFU0939F1Z") == "V"
    assert checksum_char("29AAGCB7383J1Z") == "4"


def test_gstin_errors():
    assert gstin_errors("27AAPFU0939F1ZV") == []
    assert any("check character" in e for e in gstin_errors("27AAPFU0939F1ZA"))
    assert gstin_errors("27AAPFU0939F1Z")  # too short
    assert any("unknown state" in e for e in gstin_errors("99AAPFU0939F1Z" + checksum_char("99AAPFU0939F1Z")))


def test_state_code_forms():
    assert state_code("33") == state_code("Tamil Nadu") == state_code("33-Tamil Nadu") == "33"
    assert state_code("7") == "07"
    assert state_code("Atlantis") is None


# ---- register parsing ------------------------------------------------------

def test_taxes_computed_from_place_of_supply(tmp_path):
    reg = read_sales(_csv(tmp_path, [
        "A1,2026-11-01,invoice,,X,Karnataka,taxable,9983,NA,1,1000,18,,,,",
        "A2,2026-11-01,invoice,,Y,Kerala,taxable,9983,NA,1,1000,18,,,,",
    ]), HOME)
    assert not reg.errors
    intra, inter = (d.first for d in reg.documents)
    assert (intra.cgst, intra.sgst, intra.igst) == (Decimal("90.00"), Decimal("90.00"), 0)
    assert (inter.igst, inter.cgst) == (Decimal("180.00"), 0)


def test_wrong_tax_split_is_an_error(tmp_path):
    # Intra-state supply charged IGST: a classic mistake.
    reg = read_sales(_csv(tmp_path, ["A1,2026-11-01,invoice,,X,Karnataka,taxable,9983,NA,1,1000,18,180,,,"]), HOME)
    assert any("IGST" in i.message for i in reg.errors)


def test_bad_rows_are_reported(tmp_path):
    reg = read_sales(_csv(tmp_path, [
        "A1,2026-13-01,invoice,29AAAAA0000A1ZZ,X,Karnataka,taxable,9983,NA,1,1000,18,,,,",
        "A2,2026-11-01,invoice,,Y,Narnia,taxable,9983,NA,1,1000,17,,,,",
        "A3,2026-11-01,invoice,,Y,Kerala,taxable,,NA,1,1000,18,,,,",
    ]), HOME)
    msgs = " | ".join(i.message for i in reg.errors)
    assert "not a date" in msgs and "check character" in msgs
    assert "Narnia" in msgs and "not a GST rate" in msgs and "hsn is empty" in msgs


def test_hsn_digits_depend_on_turnover(tmp_path):
    row = ["A1,2026-11-01,invoice,,X,Karnataka,taxable,9983,NA,1,1000,18,,,,"]
    assert not read_sales(_csv(tmp_path, row), HOME, turnover_inr=10_000_000).errors
    assert read_sales(_csv(tmp_path, row), HOME, turnover_inr=60_000_000).errors


# ---- GSTR-1 ----------------------------------------------------------------

def test_gstr1_tables(pack):
    assert not pack.errors
    g = pack.gstr1
    assert g["gstin"] == HOME and g["fp"] == "112026"
    b2b = {x["ctin"]: x["inv"] for x in g["b2b"]}
    assert set(b2b) == {"29AABCK7777L1ZQ", "27AAICS3030S1ZV", "33AACCM2020N1ZS"}
    inv = b2b["27AAICS3030S1ZV"][0]
    assert inv["val"] == 342200 and inv["pos"] == "27" and inv["idt"] == "05-11-2026"
    assert inv["itms"][0]["itm_det"] == {"txval": 290000, "rt": 18, "iamt": 52200, "camt": 0, "samt": 0, "csamt": 0}
    assert b2b["33AACCM2020N1ZS"][0]["inv_typ"] == "SEWOP"
    # Inter-state B2C over Rs 1 lakh -> B2CL; small intra-state B2C -> B2CS.
    assert g["b2cl"][0]["pos"] == "33" and g["b2cl"][0]["inv"][0]["inum"] == "INV-103"
    assert g["b2cs"] == [{"sply_ty": "INTRA", "pos": "29", "typ": "OE", "txval": 20000, "rt": 18, "camt": 1800, "samt": 1800, "csamt": 0}]
    assert g["exp"][0]["exp_typ"] == "WOPAY"
    assert g["cdnr"][0]["nt"][0]["ntty"] == "C"
    assert g["nil"]["inv"] == [{"sply_ty": "INTRAB2C", "expt_amt": 10000, "nil_amt": 0, "ngsup_amt": 0}]


def test_gstr1_hsn_split_and_nets_credit_notes(pack):
    hsn = pack.gstr1["hsn"]
    b2b = {r["hsn_sc"]: r for r in hsn["hsn_b2b"]}
    # 150000 + 200000 + 80000 (SEZ) - 10000 (credit note)
    assert b2b["998314"]["txval"] == 420000
    assert list(hsn["hsn_b2b"][0])[0] == "hsn_sc"
    assert {r["hsn_sc"] for r in hsn["hsn_b2c"]} == {"847130", "998314", "999293"}


def test_doc_issue_counts_cancelled(pack):
    det = {d["doc_num"]: d["docs"][0] for d in pack.gstr1["doc_issue"]["doc_det"]}
    assert det[1] == {"num": 1, "from": "INV-101", "to": "INV-108", "totnum": 8, "cancel": 1, "net_issue": 7}
    assert det[5]["totnum"] == 1


def test_b2cl_threshold(tmp_path):
    p = CompanyProfile.load(EX / "pvt_ltd_regular.toml")
    sales = _csv(tmp_path, [
        "A1,2026-11-01,invoice,,X,Kerala,taxable,9983,NA,1,100000,18,,,,",   # value 118000 > 1 lakh
        "A2,2026-11-01,invoice,,Y,Kerala,taxable,9983,NA,1,80000,18,,,,",    # 94400 -> B2CS
    ])
    g = gst_report.prepare(p, "2026-11", sales).gstr1
    assert [i["inum"] for i in g["b2cl"][0]["inv"]] == ["A1"]
    assert g["b2cs"][0]["sply_ty"] == "INTER" and g["b2cs"][0]["txval"] == 80000


def test_qrmp_period_is_the_quarter(tmp_path):
    p = CompanyProfile.load(EX / "opc_qrmp.toml")
    sales = tmp_path / "s.csv"
    sales.write_text(HEADER + "\n".join([
        "Q1,2026-10-05,invoice,,X,Tamil Nadu,taxable,9983,NA,1,1000,18,,,,",
        "Q2,2026-12-20,invoice,,X,Tamil Nadu,taxable,9983,NA,1,1000,18,,,,",
        "Q3,2027-01-02,invoice,,X,Tamil Nadu,taxable,9983,NA,1,1000,18,,,,",
    ]) + "\n")
    pack = gst_report.prepare(p, "2026-11", sales)
    assert pack.period.fp == "122026" and pack.period.quarterly
    assert pack.gstr1["b2cs"][0]["txval"] == 2000
    assert any("outside" in i.message for i in pack.issues)


def test_composition_is_refused(profile_factory):
    p = profile_factory(gst={"registered": True, "scheme": "composition", "gstin": HOME})
    with pytest.raises(ValueError, match="composition"):
        gst_report.prepare(p, "2026-11", "x.csv")


# ---- GSTR-3B ---------------------------------------------------------------

def test_gstr3b_tables(pack):
    s = pack.gstr3b["sup_details"]
    assert s["osup_det"] == {"txval": 585000, "iamt": 76500, "camt": 14400, "samt": 14400, "csamt": 0}
    assert s["osup_zero"]["txval"] == 580000
    assert s["osup_nil_exmp"]["txval"] == 10000
    assert s["isup_rev"] == {"txval": 65000, "iamt": 7200, "camt": 2250, "samt": 2250, "csamt": 0}
    itc = {r["ty"]: r for r in pack.gstr3b["itc_elg"]["itc_avl"]}
    assert itc["IMPS"]["iamt"] == 7200 and itc["ISRC"]["camt"] == 2250
    assert itc["OTH"] == {"ty": "OTH", "iamt": 13500, "camt": 5600, "samt": 5600, "csamt": 0}
    assert pack.gstr3b["itc_elg"]["itc_rev"][0]["camt"] == 200  # blocked credit reversed
    assert pack.gstr3b["itc_elg"]["itc_net"]["camt"] == 7650
    assert pack.gstr3b["inter_sup"]["unreg_details"] == [{"pos": "33", "txval": 135000, "iamt": 24300}]


def test_cash_payable(pack):
    cash = pack.set_off.cash
    assert cash["iamt"] == Decimal("63000.00")  # 76500 - 20700 ITC + 7200 reverse charge
    assert cash["camt"] == cash["samt"] == Decimal("9000.00")


def z(**kw):
    return {h: Decimal(kw.get(h, 0)) for h in HEADS}


def test_set_off_igst_credit_goes_where_needed():
    # IGST credit left after IGST should cover the head whose own credit falls short.
    so = set_off(z(iamt=100, camt=500, samt=500), z(iamt=600, camt=500, samt=0), z())
    assert so.cash == z(iamt=0, camt=0, samt=0)
    assert so.used[("iamt", "samt")] == 500


def test_set_off_never_crosses_cgst_and_sgst():
    so = set_off(z(camt=100, samt=0), z(samt=100), z())
    assert so.cash["camt"] == 100 and so.carried_forward["samt"] == 100


def test_set_off_reverse_charge_always_cash():
    so = set_off(z(), z(iamt=1000), z(iamt=180))
    assert so.cash["iamt"] == 180 and so.carried_forward["iamt"] == 1000


# ---- CLI -------------------------------------------------------------------

def test_cli_prepare_writes_files(tmp_path, capsys):
    rc = main(["gst", "prepare", str(EX / "pvt_ltd_regular.toml"), "--sales", str(EX / "books/sales_2026-11.csv"),
               "--purchases", str(EX / "books/purchases_2026-11.csv"), "--period", "2026-11", "--out", str(tmp_path)])
    assert rc == 0
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["GSTR1_29AAFCE4242B1ZZ_112026.json", "GSTR3B_29AAFCE4242B1ZZ_112026.json", "GST_filing_pack_112026.md"]
    json.loads((tmp_path / names[0]).read_text())
    md = (tmp_path / names[2]).read_text()
    assert "Prepare Offline" in md and "81,000.00" in md
    assert "81,000.00" in capsys.readouterr().out


def test_cli_errors_block_json(tmp_path):
    sales = _csv(tmp_path, ["A1,2026-11-01,invoice,,X,Karnataka,taxable,9983,NA,1,1000,18,180,,,"])
    out = tmp_path / "out"
    rc = main(["gst", "prepare", str(EX / "pvt_ltd_regular.toml"), "--sales", str(sales), "--period", "2026-11", "--out", str(out)])
    assert rc == 1
    assert [p.name for p in out.iterdir()] == ["GST_filing_pack_112026.md"]


def test_cli_validate(tmp_path):
    assert main(["gst", "validate", str(EX / "pvt_ltd_regular.toml"), "--sales", str(EX / "books/sales_2026-11.csv")]) == 0
