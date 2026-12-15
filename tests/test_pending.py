"""Placeholders for tests of later steps, and a check that every expected_results.json key is tested."""
from pathlib import Path

import pytest


def test_every_expected_case_is_referenced_by_a_test(expected):
    sources = "\n".join(
        path.read_text(encoding="utf-8")
        for path in Path(__file__).parent.glob("test_*.py")
        if path != Path(__file__)
    )
    missing = [key for key in expected if f'"{key}"' not in sources]
    assert missing == []


@pytest.mark.skip(reason="step 9")
def test_a01_eham_lfpg_fixm_validates_against_xsd():
    """Step 9: validate fixm/EHAM-LFPG_TST100_FFP.xml against FFICE-Msg-1.1.0 FiledFlightPlan.xsd."""
    raise NotImplementedError


@pytest.mark.skip(reason="step 9")
def test_ourairports_fetch_script():
    """Step 9: tools/fetch_ourairports.py downloads airports.csv into data/navdata/ (moved here from step 3)."""
    raise NotImplementedError
