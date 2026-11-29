from smallco_compliance import RuleSet

EXPECTED_FORMS = {
    "AOC-4", "AOC-4 (OPC)", "MGT-7", "MGT-7A", "MGT-7A (OPC)", "DIR-3 KYC Web", "DPT-3", "MSME-1",
    "ADT-1", "INC-20A", "LLP Form 8", "LLP Form 11",
    "GSTR-1", "GSTR-3B", "CMP-08", "GSTR-4", "GSTR-9", "GSTR-9C", "PMT-06", "IFF",
}


def test_bundled_rules_load_and_validate():
    rules = RuleSet.bundled().rules
    assert len(rules) >= 20
    assert {r.form for r in rules} >= EXPECTED_FORMS


def test_every_rule_has_law_and_notes():
    for r in RuleSet.bundled().rules:
        assert r.law, r.id
        assert r.notes, r.id


def test_uncertain_rules_are_flagged():
    flagged = {r.id for r in RuleSet.bundled().rules if r.needs_verification}
    assert {"dir-3-kyc", "mgt-7a-opc", "gstr-4", "gstr-9"} <= flagged
