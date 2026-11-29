import json

from smallco_compliance.cli import main


def test_upcoming_text(capsys):
    assert main(["upcoming", "examples/opc_qrmp.toml", "--from", "2026-11-29", "--days", "60"]) == 0
    out = capsys.readouterr().out
    assert "MGT-7A (OPC)" in out and "2026-11-29" in out
    assert "PMT-06" in out


def test_upcoming_json(capsys):
    main(["upcoming", "examples/llp_composition.toml", "--from", "2027-01-01", "--days", "180", "--json"])
    data = json.loads(capsys.readouterr().out)
    forms = [d["form"] for d in data["deadlines"]]
    assert forms[0] == "CMP-08"
    assert "LLP Form 11" in forms and "GSTR-4" in forms


def test_rules_and_check(capsys):
    assert main(["rules", "--authority", "gst"]) == 0
    out = capsys.readouterr().out
    assert "cmp-08" in out and "aoc-4" not in out
    assert main(["check", "examples/pvt_ltd_regular.toml"]) == 0
    assert "Small company:  yes" in capsys.readouterr().out
