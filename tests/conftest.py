from datetime import date

import pytest

from smallco_compliance import CompanyProfile


def make(**kw) -> CompanyProfile:
    base = {
        "name": "Test Co",
        "entity_type": "private_limited",
        "incorporation_date": date(2020, 5, 1),
        "paid_up_capital_inr": 100000,
        "turnover_inr": 1000000,
        "dir3_kyc_last_fy": "2025-26",
    }
    base.update(kw)
    return CompanyProfile.from_dict(base)


@pytest.fixture
def profile_factory():
    return make
