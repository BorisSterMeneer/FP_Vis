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


def test_a01_eham_lfpg_fixm_validates_against_xsd():
    """Step 9: validate fixm/EHAM-LFPG_TST100_FFP.xml against FFICE-Msg-1.1.0 FiledFlightPlan.xsd."""
    from lxml import etree

    root = Path(__file__).resolve().parent.parent
    xsd_path = next(root.glob("data/schemas/**/FiledFlightPlan.xsd"))
    schema = etree.XMLSchema(etree.parse(str(xsd_path)))
    document = etree.parse(str(root / "testdata/fixm/EHAM-LFPG_TST100_FFP.xml"))
    assert schema.validate(document), "\n".join(str(error) for error in schema.error_log)


def test_ourairports_fetch_script(tmp_path, monkeypatch):
    """Step 9: tools/fetch_ourairports.py downloads airports.csv into data/navdata/."""
    import tools.fetch_ourairports as fetch

    class Response:
        content = b"id,ident,type,latitude_deg,longitude_deg\n"

        def raise_for_status(self):
            return None

    monkeypatch.setattr(fetch.requests, "get", lambda *args, **kwargs: Response())
    output = tmp_path / "navdata" / "airports.csv"
    result = fetch.fetch_ourairports(output=output)
    assert result == output
    assert output.read_bytes() == Response.content
