import json
import tomllib
from pathlib import Path

import pytest

from smallco_compliance import CompanyProfile
from smallco_compliance.cli import main
from smallco_compliance.intake import IntakeError, dumps, load_submission

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "onboarding_submission.json"


def example() -> dict:
    return json.loads(EXAMPLE.read_text())


def test_example_submission_converts_to_a_loadable_profile():
    sub = load_submission(EXAMPLE)
    assert sub.ref == "SC-EXAM-PL"
    assert sub.problems == []
    profile = CompanyProfile.from_dict(tomllib.loads(sub.profile_toml()))
    assert profile.entity_type.value == "opc"
    assert profile.gst.scheme.value == "qrmp"
    assert str(profile.incorporation_date) == "2024-06-15"
    records = tomllib.loads(sub.records_toml())
    assert records["cin"] == "U62099TN2024OPC170001"
    assert records["directors"][0]["din"] == "01234567"
    assert str(records["auditor"]["appointed_on"]) == "2024-07-10"


def test_unknown_profile_keys_are_parked_in_records():
    raw = example()
    raw["profile"]["shoe_size"] = 9
    sub = load_submission(raw)
    assert "shoe_size" not in sub.profile
    assert sub.records["intake_extra"] == {"shoe_size": 9}
    sub.company  # still loads


def test_bad_identifiers_are_reported():
    raw = example()
    raw["profile"]["gst"]["gstin"] = "33AABCE1234F1ZD"
    raw["records"]["directors"][0]["din"] = "123"
    problems = load_submission(raw).problems
    assert any("GSTIN" in p for p in problems)
    assert any("DIN" in p for p in problems)


@pytest.mark.parametrize("mutate", [
    lambda r: r.pop("profile"),
    lambda r: r.update(schema="something-else/9"),
    lambda r: r["profile"].update(entity_type="partnership"),
    lambda r: r["profile"].update(incorporation_date="2024-02-31"),
])
def test_invalid_submissions_are_rejected(mutate):
    raw = example()
    mutate(raw)
    with pytest.raises(IntakeError):
        load_submission(raw)


def test_agm_dates_are_written_as_toml_dates():
    raw = example()
    raw["profile"].update(entity_type="private_limited", agm_dates={"2025-26": "2026-09-25"})
    text = load_submission(raw).profile_toml()
    assert '"2025-26" = 2026-09-25' in text
    assert str(tomllib.loads(text)["agm_dates"]["2025-26"]) == "2026-09-25"


def test_dumps_escapes_strings():
    text = dumps({"name": 'A "quoted"\nname', "nested": {"k": "v"}})
    assert tomllib.loads(text) == {"name": 'A "quoted"\nname', "nested": {"k": "v"}}


def test_cli_intake_writes_files_and_refuses_to_overwrite(tmp_path, capsys):
    out = tmp_path / "client"
    assert main(["intake", str(EXAMPLE), "--out", str(out)]) == 0
    assert (out / "profile.toml").exists() and (out / "records.toml").exists()
    assert "Example Ventures" in capsys.readouterr().out
    assert main(["intake", str(EXAMPLE), "--out", str(out)]) == 2
    assert main(["intake", str(EXAMPLE), "--out", str(out), "--force"]) == 0
