import copy
from datetime import date
from pathlib import Path

import pytest

from smallco_compliance import CompanyProfile
from smallco_compliance.cli import main
from smallco_compliance.filing import mca

EX = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def opc():
    return CompanyProfile.load(EX / "opc_qrmp.toml")


@pytest.fixture
def records():
    return mca.Records.load(EX / "opc_records.toml")


def edited(rec, fn):
    raw = copy.deepcopy(rec.raw)
    fn(raw)
    return mca.Records(raw)


def test_aoc4_opc(opc, records):
    pack = mca.aoc4(opc, records, "2025-26")
    assert pack.errors == []
    t = pack.data["totals"]
    assert t["assets"] == t["equity_and_liabilities"] == 1515000
    assert t["profit_after_tax"] == 560000
    assert pack.due == [("AOC-4 (OPC)", date(2026, 9, 27))]
    assert pack.data["cash_flow_statement_required"] is False
    assert "sole director" in pack.data["signatory"]


def test_aoc4_unbalanced_and_no_auditor(opc, records):
    def break_it(raw):
        raw["financials"]["2025-26"]["trade_payables"] += 5000
        del raw["auditor"]
    pack = mca.aoc4(opc, edited(records, break_it), "2025-26")
    assert any("does not balance" in e for e in pack.errors)
    assert any("auditor" in e for e in pack.errors)


def test_aoc4_missing_year(opc, records):
    assert any("missing" in e for e in mca.aoc4(opc, records, "2026-27").errors)


def test_mgt7a_opc(opc, records):
    pack = mca.mgt7a(opc, records, "2025-26")
    assert pack.form == "MGT-7A" and pack.errors == []
    assert pack.data["share_capital"]["paid_up_inr"] == 100000
    assert pack.data["nominee"]["name"] == "Arun Raman"
    assert pack.due == [("MGT-7A (OPC)", date(2026, 11, 29))]


def test_mgt7a_opc_rules(opc, records):
    def two_members(raw):
        raw["members"].append({"name": "B", "shares": 1})
        del raw["nominee"]
    errs = mca.mgt7a(opc, edited(records, two_members), "2025-26").errors
    assert any("exactly one member" in e for e in errs)
    assert any("nominee" in e for e in errs)
    assert any("shares but" in e for e in errs)


def test_mgt7_for_non_small_company(profile_factory, records):
    p = profile_factory(turnover_inr=2_000_000_000)
    pack = mca.mgt7a(p, records, "2025-26")
    assert pack.form == "MGT-7"
    assert any("at least 2 director" in e for e in pack.errors)
    assert any("four" in w for w in pack.warnings)


def test_cin_must_match_opc(opc, records):
    rec = edited(records, lambda r: r.update(cin="U62099TN2024PTC170001"))
    assert any("OPC marker" in e for e in mca.aoc4(opc, rec, "2025-26").errors)


def test_dir3kyc(opc, records):
    pack = mca.dir3kyc(opc, records, date(2028, 5, 1))
    d = pack.data["directors"][0]
    assert d["next_due"] == date(2028, 6, 30) and d["status"] == "due within 90 days"
    assert any("DSC expires" in w for w in pack.warnings)


def test_cli_mca(tmp_path, opc):
    rc = main(["mca", "aoc4", str(EX / "opc_qrmp.toml"), "--records", str(EX / "opc_records.toml"), "--fy", "2025-26", "--out", str(tmp_path)])
    assert rc == 0
    md = (tmp_path / "AOC-4_FY2025-26.md").read_text()
    assert "27 Sep 2026" in md and "Before you file" in md
