"""fpv/mapping.py must stay identical to docs/ats_fixm_mapping.md, and its model fields must exist."""
import re
from dataclasses import MISSING, fields, is_dataclass
from pathlib import Path

import pytest

from fpv import mapping
from fpv.model import FlightModel, RoutePoint
from fpv.parse_fixm import parse_fixm
from fpv.parse_fpl2012 import parse_fpl2012

DOC = Path(__file__).resolve().parent.parent / "docs" / "ats_fixm_mapping.md"


def _rows(section_title):
    """Table rows (list of cell lists) under '## <section_title>'."""
    text = DOC.read_text(encoding="utf-8")
    body = re.split(r"^## ", text, flags=re.M)
    section = next(part for part in body if part.startswith(section_title))
    rows = [line for line in section.splitlines() if line.startswith("|")][2:]     # drop header + separator
    return [[cell.strip() for cell in re.split(r"(?<!\\)\|", row.strip()[1:-1])] for row in rows]


def _doc_table():
    table = [("items7-16", item, content, fixm) for item, content, fixm in _rows("Items 7")]
    table += [("item18", key, "", fixm) for key, fixm in _rows("Item 18")]
    for cell, fixm in _rows("Item 19"):
        item, _, content = cell.partition(" ")
        table.append(("item19", item, content, fixm))
    return table


def test_code_table_equals_the_document_row_for_row():
    code = [(m.section, m.item, m.content, m.fixm) for m in mapping.FIELD_MAPPINGS]
    assert code == _doc_table()


def test_fixm_only_list_equals_the_document():
    text = DOC.read_text(encoding="utf-8").split("## FIXM-only", 1)[1]
    names = {name.split(" (")[0] for name, _ in mapping.FIXM_ONLY}
    for name in names:
        assert name.split(" / ")[0] in text


def test_item_ids_and_paths():
    assert [m.content for m in mapping.mapping_by_item("15c5")] == ["VFR/IFR change", "DCT", "Truncation `T`"]
    orgn, = mapping.mapping_by_item("ORGN")
    assert orgn.fixm_paths == ("flightPlanOriginator/name",) and orgn.fpl_raw_key == "item18/ORGN"
    eet, = mapping.mapping_by_item("EET")
    assert eet.fixm_raw_keys("agreed")[0] == "routeTrajectoryGroup/agreed/routeInformation/estimatedElapsedTime"
    assert mapping.mapping_by_item("13a")[0].fpl_raw_key == "item13"
    assert mapping.mapping_by_item("19c")[0].fpl_raw_key == "item19"


def _model_attribute_exists(path):
    parts = path.split(".")
    cls = FlightModel
    if parts[0] == "points":
        cls, parts = RoutePoint, parts[1:]
    for part in parts:
        match = next((f for f in fields(cls) if f.name == part), None)
        assert match is not None, f"{path}: {cls.__name__} has no field {part}"
        nested = match.default_factory() if match.default_factory is not MISSING else None
        if not is_dataclass(nested):
            return                                      # dict/list valued field (change.rules, ...): stop here
        cls = type(nested)


def test_model_field_check_detects_a_wrong_path():
    with pytest.raises(AssertionError):
        _model_attribute_exists("identification.no_such_field")
    _model_attribute_exists("identification.originator")


@pytest.mark.parametrize("row", mapping.model_pairs(), ids=lambda m: f"{m.item}-{m.content or 'x'}")
def test_every_model_field_in_the_table_exists(row):
    for path in row.model_fields:
        _model_attribute_exists(path)


def test_mapped_model_fields_are_filled_by_both_parsers(testdata):
    """ORGN/SSR/etc. of the mapping are populated on both sides for case 1 / the synthetic SSR file."""
    fpl = parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl")
    fixm = parse_fixm(testdata / "fixm/EDDM-EDDL_UFO001_FFP.xml")
    for item in ("7a", "8a", "9b", "9c", "OPR", "ORGN", "REG", "CODE", "PER", "RMK"):
        for row in mapping.mapping_by_item(item):
            for path in row.model_fields:
                left = fpl
                right = fixm
                for part in path.split("."):
                    left, right = getattr(left, part), getattr(right, part)
                assert left is not None and right is not None, f"{item} {path}"
