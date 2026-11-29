"""The onboarding form's JavaScript engine must agree with the Python engine.

Runs web/onboarding/engine.js under Node (skipped when Node is not installed).
"""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
import tomllib
from datetime import date
from pathlib import Path

import pytest

from smallco_compliance import CompanyProfile
from smallco_compliance.schedule import Calendar

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "web" / "onboarding" / "tests" / "run_engine.js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def run_js(profiles, start, end, checks=()):
    req = {"profiles": profiles, "start": start, "end": end, "checks": list(checks)}
    res = subprocess.run([NODE, str(RUNNER)], input=json.dumps(req), capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def _jsonable(d):
    return json.loads(json.dumps(d, default=lambda v: v.isoformat()))


def example_profiles():
    for path in sorted((ROOT / "examples").glob("*.toml")):
        raw = tomllib.loads(path.read_text())
        if "entity_type" in raw:
            yield _jsonable(raw)


def generated_profiles():
    types = ["opc", "private_limited", "public_unlisted", "section8", "llp"]
    gst = [
        {"registered": False},
        {"registered": True, "scheme": "regular", "state": "Karnataka", "registration_date": "2023-07-10"},
        {"registered": True, "scheme": "qrmp", "state": "Delhi"},
        {"registered": True, "scheme": "qrmp", "state": "Nowhere"},
        {"registered": True, "scheme": "composition", "state": "Sikkim"},
    ]
    incs = ["2019-04-01", "2024-01-15", "2025-03-31", "2025-11-02"]
    for i, (t, g, inc) in enumerate(itertools.product(types, gst, incs)):
        yield {
            "name": f"Co {i}",
            "entity_type": t,
            "incorporation_date": inc,
            "paid_up_capital_inr": [100000, 200_000_000][i % 2],
            "turnover_inr": [1_500_000, 30_000_000, 80_000_000][i % 3],
            "has_loans_or_deposits": i % 2 == 0,
            "has_msme_dues": i % 3 == 0,
            "auditor_appointed_at_next_agm": i % 4 == 0,
            "is_holding_or_subsidiary": i % 5 == 0,
            "dir3_kyc_last_fy": [None, "2025-26", "2023-24"][i % 3],
            "agm_dates": {"2025-26": "2026-09-20"} if i % 2 else {},
            "gst": g,
        }


def _strip_none(d):
    if isinstance(d, dict):
        return {k: _strip_none(v) for k, v in d.items() if v is not None and v != {}}
    return d


def python_result(raw, start, end):
    p = CompanyProfile.from_dict(_strip_none(raw))
    return {
        "deadlines": [
            {
                "rule_id": d.rule.id, "due_date": d.due_date.isoformat(), "period": d.period,
                "optional": d.optional, "assumption": d.assumption,
            }
            for d in Calendar(p).deadlines(start, end)
        ],
        "warnings": p.warnings(),
        "small": p.is_small_company,
    }


def test_rules_data_is_up_to_date():
    res = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_onboarding_data.py"), "--check"])
    assert res.returncode == 0, "run python scripts/build_onboarding_data.py"


@needs_node
def test_js_engine_matches_python_engine():
    profiles = list(example_profiles()) + list(generated_profiles())
    start, end = date(2024, 1, 1), date(2029, 12, 31)
    js = run_js(profiles, start.isoformat(), end.isoformat())["out"]
    assert len(js) == len(profiles)
    for raw, got in zip(profiles, js):
        want = python_result(raw, start, end)
        assert got["deadlines"] == want["deadlines"], raw["name"]
        assert got["warnings"] == want["warnings"], raw["name"]
        assert got["small"] == want["small"], raw["name"]


@needs_node
def test_js_toml_round_trips_into_a_loadable_profile():
    profiles = list(example_profiles()) + list(generated_profiles())[:12]
    js = run_js(profiles, "2026-01-01", "2026-01-02")["out"]
    for raw, got in zip(profiles, js):
        parsed = tomllib.loads(got["toml"])
        assert _jsonable(parsed) == _jsonable(_strip_none(raw))
        CompanyProfile.from_dict(parsed)


@needs_node
def test_js_id_checks():
    checks = [
        ["checkGSTIN", "33AABCE1234F1ZC"],
        ["checkGSTIN", "33AABCE1234F1ZD"],
        ["checkGSTIN", "33AABCE1234F1ZC", "AABCX1234F"],
        ["checkCIN", "U62099TN2024OPC170001", "opc", 2024],
        ["checkCIN", "U62099TN2024PTC170001", "opc", 2024],
        ["checkCIN", "U62099TN2024PTC170001", "private_limited", 2023],
        ["checkCIN", "U62099TN2024PTC17000", "private_limited"],
        ["checkLLPIN", "aab-1234"],
        ["checkDIN", "0123456"],
        ["checkMobile", "+91 98765 43210"],
        ["checkMobile", "12345"],
        ["checkPAN", "ABCPR1234K", "person"],
        ["checkPAN", "ABCPR1234K", "company"],
    ]
    r = run_js([], "2026-01-01", "2026-01-02", checks)["checks"]
    assert r[0]["ok"] and r[0]["state"] == "Tamil Nadu" and "warning" not in r[0]
    assert not r[1]["ok"]
    assert r[2]["ok"] and "PAN" in r[2]["warning"]
    assert r[3]["ok"] and "warning" not in r[3]
    assert not r[4]["ok"]
    assert r[5]["ok"] and "2024" in r[5]["warning"]
    assert not r[6]["ok"]
    assert r[7]["ok"]
    assert not r[8]["ok"]
    assert r[9] == {"ok": True, "normalized": "919876543210"}
    assert not r[10]["ok"]
    assert r[11] == {"ok": True}
    assert r[12]["ok"] and "warning" in r[12]


@needs_node
def test_js_and_python_write_the_same_toml_data():
    from smallco_compliance.intake import load_submission

    raw = json.loads((ROOT / "examples" / "onboarding_submission.json").read_text())
    sub = load_submission(raw)
    js = run_js([raw["profile"], raw["records"]], "2026-01-01", "2026-01-02")["out"]
    assert tomllib.loads(js[0]["toml"]) == tomllib.loads(sub.profile_toml())
    assert tomllib.loads(js[1]["toml"]) == tomllib.loads(sub.records_toml())
