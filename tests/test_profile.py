from datetime import date

from smallco_compliance import CompanyProfile, EntityType, GSTScheme


def test_load_example(tmp_path):
    p = CompanyProfile.load("examples/opc_qrmp.toml")
    assert p.entity_type is EntityType.OPC
    assert p.gst.scheme is GSTScheme.QRMP
    assert p.gst.state_category() == "X"
    assert p.incorporation_date == date(2024, 6, 15)


def test_small_company_thresholds(profile_factory):
    assert profile_factory(paid_up_capital_inr=10_00_00_000, turnover_inr=100_00_00_000).is_small_company
    assert not profile_factory(paid_up_capital_inr=10_00_00_001).is_small_company
    assert not profile_factory(turnover_inr=100_00_00_001).is_small_company
    assert not profile_factory(is_holding_or_subsidiary=True).is_small_company
    assert not profile_factory(entity_type="public_unlisted").is_small_company
    assert not profile_factory(entity_type="opc").is_small_company  # OPC handled by its own rules


def test_state_category_case_insensitive(profile_factory):
    p = profile_factory(gst={"registered": True, "scheme": "qrmp", "state": "uttar pradesh"})
    assert p.gst.state_category() == "Y"


def test_warnings(profile_factory):
    p = profile_factory(turnover_inr=6_00_00_000, gst={"registered": True, "scheme": "qrmp", "state": "Delhi"})
    assert any("QRMP" in w for w in p.warnings())
    p = profile_factory(turnover_inr=2_00_00_000, gst={"registered": True, "scheme": "composition"})
    assert any("composition" in w for w in p.warnings())
    p = profile_factory(turnover_inr=1_00_00_000, gst={"registered": True, "scheme": "composition", "state": "Sikkim"})
    assert any("composition" in w for w in p.warnings())
