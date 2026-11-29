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


def test_mark_filed_and_overdue(tmp_path, capsys):
    status = str(tmp_path / "s.json")
    args = ["overdue", "examples/opc_qrmp.toml", "--as-of", "2026-11-29", "--since", "2026-09-01", "--status", status]
    assert main(args) == 1
    assert "AOC-4 (OPC)" in capsys.readouterr().out
    assert main(["mark-filed", "examples/opc_qrmp.toml", "aoc-4-opc", "FY 2025-26", "--on", "2026-09-20",
                 "--status", status]) == 0
    capsys.readouterr()
    main(args)
    assert "AOC-4 (OPC)" not in capsys.readouterr().out
    assert main(["mark-filed", "examples/opc_qrmp.toml", "nope", "x", "--status", status]) == 2


def test_ics_and_remind(tmp_path, capsys):
    out = tmp_path / "c.ics"
    assert main(["ics", "examples/opc_qrmp.toml", "--from", "2026-11-29", "--days", "90", "-o", str(out)]) == 0
    assert out.read_text().startswith("BEGIN:VCALENDAR")
    assert main(["remind", "examples/opc_qrmp.toml", "--as-of", "2026-11-22", "--dry-run",
                 "--status", str(tmp_path / "s.json")]) == 0
    assert "DUE SOON" in capsys.readouterr().out
