"""Step 6: summary and decoded fields for the side panel (fpv/decode.py, labels and paths from fpv/mapping.py)."""
from dataclasses import asdict
from io import BytesIO
from pathlib import Path

import pytest

from app import app
from fpv import decode, mapping
from fpv.navdata import Navdata
from fpv.parse_fixm import parse_fixm
from fpv.parse_fpl2012 import parse_fpl2012
from fpv.profile import estimate_profile

FIXTURES = Path(__file__).parent / "fixtures"
MAPPED = [(m.section, m.item) for m in mapping.FIELD_MAPPINGS]


def rows_of(panel, group_id):
    return next(g for g in panel["decoded"] if g["id"] == group_id)["rows"]


def row(panel, item, label=None):
    found = [r for g in panel["decoded"] if g["id"] in ("items7-16", "item18", "item19") for r in g["rows"]
             if r["item"] == item and (label is None or r["label"] == label)]
    assert len(found) == 1, f"{item}: {len(found)} rows"
    return found[0]


def raw_text(r):
    return " ".join(x["text"] for x in r["raw"])


def test_case2_capabilities_match_expected_and_each_other(testdata, expected):
    case = expected["a01_EHAM_LFPG"]
    models = [parse_fpl2012(testdata / case["fpl"]), parse_fixm(testdata / case["fixm"])]
    for model in models:
        actual = asdict(model.capabilities)
        assert {key: actual[key] for key in case["capabilities"]} == case["capabilities"]
    assert case["capabilities_equal_fpl_fixm"]
    assert models[0].capabilities == models[1].capabilities


@pytest.mark.parametrize("filename,parser,expected_warning", [
    ("fpl2012/EDDM-EDDL_UFO001.fpl", parse_fpl2012, True),
    ("fixm/EDDM-EDDL_UFO001_FFP.xml", parse_fixm, True),
    ("fpl2012/EHAM-LFPG_TST100.fpl", parse_fpl2012, False),
    ("fixm/EHAM-LFPG_TST100_FFP.xml", parse_fixm, False),
])
def test_pbn_consistency_warning_is_next_to_field(testdata, filename, parser, expected_warning):
    model = parser(testdata / filename)
    warning = "PBN/ filed without R in item 10a"
    assert (warning in model.warnings) == expected_warning
    assert row(decode.build_panel(model), "PBN")["warnings"] == ([warning] if expected_warning else [])


def test_no_pbn_does_not_warn_without_r():
    model = parse_fpl2012("(FPL-TST1-IS\n-A320/M-S/S\n-EHAM0900\n-N0420F300 DCT 5200N00430E\n"
                          "-LFPG0036\n-DOF/261215)")
    assert "PBN/ filed without R in item 10a" not in model.warnings


@pytest.fixture(scope="module")
def case1(testdata):
    fpl = parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl")
    fixm = parse_fixm(testdata / "fixm/EDDM-EDDL_UFO001_FFP.xml")
    return decode.build_panel(fpl), decode.build_panel(fixm)


# ---------------------------------------------------------------- structure comes from mapping.py

@pytest.mark.parametrize("which", [0, 1], ids=["FPL2012", "FIXM"])
def test_rows_are_the_mapping_rows_with_their_labels_and_paths(case1, which):
    panel = case1[which]
    rows = [r for gid in ("items7-16", "item18", "item19") for r in rows_of(panel, gid)]
    assert [r["item"] for r in rows] == [m.item for m in mapping.FIELD_MAPPINGS]
    for r, m in zip(rows, mapping.FIELD_MAPPINGS):
        assert r["fixm_path"] == m.fixm
        assert r["label"] == (m.content or decode.ITEM18_NAMES[m.item])
    assert [r["label"] for r in rows_of(panel, "fixm_only")] == [name for name, _ in mapping.FIXM_ONLY]


def test_decode_helper_tables_refer_to_existing_mapping_rows():
    items = {(m.section, m.item) for m in mapping.FIELD_MAPPINGS}
    assert set(decode.EXTRA_FIXM_PATHS) <= items and set(decode.IGNORED_FIXM_PATHS) <= items
    assert set(decode.FIXM_ONLY_PATHS) <= {name for name, _ in mapping.FIXM_ONLY}
    assert {key for key in decode.ITEM18_NAMES} == {m.item for m in mapping.mappings_for("item18")}
    assert set(decode.ITEM19_KEYS) == {m.item for m in mapping.mappings_for("item19")}


# ---------------------------------------------------------------- case 1: raw value and meaning

def test_case1_fpl2012_shows_the_item_text_and_its_decoding(case1):
    panel = case1[0]
    assert raw_text(row(panel, "10a")) == "SDE2E3FGIJ1LOWXY" and raw_text(row(panel, "10b")) == "HB1"
    assert raw_text(row(panel, "15a")) == "N0395" and raw_text(row(panel, "15b")) == "F320"
    assert raw_text(row(panel, "15c1")) == "GIVMI1N" and raw_text(row(panel, "15c2")) == "Y101 Z850 T854"
    assert raw_text(row(panel, "15c7")) == "DOMUX2G"
    assert raw_text(row(panel, "16b")) == "0053" and raw_text(row(panel, "16c")) == "EDDG"
    assert raw_text(row(panel, "PBN")) == "A1B1C1D1O1S2" and raw_text(row(panel, "DOF")) == "240620"
    meaning = row(panel, "10a")["meaning"]
    assert any(line.startswith("J1 - CPDLC ATN VDL Mode 2") for line in meaning)
    assert any(line.startswith("Y - VHF with 8.33 kHz") for line in meaning)
    assert "395 kt true airspeed (732 km/h)" in row(panel, "15a")["meaning"]
    assert row(panel, "15b")["meaning"] == ["FL320 (32000 ft, 9754 m)"]
    assert row(panel, "8a")["meaning"] == ["I - IFR"] and row(panel, "PBN")["meaning"][0] == "A1 - RNAV 10 (RNP 10)"
    assert row(panel, "PER")["meaning"] == ["C - Category C (Vat 121-140 kt)"]
    assert row(panel, "16b")["meaning"] == ["0:53 h"]
    assert row(panel, "TYP")["present"] is False and row(panel, "19a")["present"] is False


def test_case1_fixm_shows_the_elements_and_the_same_decoding(case1):
    panel = case1[1]
    assert {x["path"]: x["text"] for x in row(panel, "10a")["raw"]} == {
        "aircraft/capabilities/communication/communicationCapabilityCode": "E2 E3 Y",
        "aircraft/capabilities/communication/datalinkCommunicationCapabilityCode": "J1",
        "aircraft/capabilities/navigation/navigationCapabilityCode": "D F G I L O W X",
        "aircraft/capabilities/standardCapabilities": "STANDARD",
    }
    assert raw_text(row(panel, "15a")) == "395.0 KT" and raw_text(row(panel, "15b")) == "320 FL"
    assert raw_text(row(panel, "16b")) == "P0Y0M0DT0H53M0S"
    assert raw_text(row(panel, "8a")) == "I" and raw_text(row(panel, "RMK")) == "TCAS EQUIPPED"
    assert raw_text(row(panel, "OPR")) == "UFO" and raw_text(row(panel, "ORGN")) == "UFO"
    assert raw_text(row(panel, "DOF")) == ""                          # no own element in FIXM
    assert {x["text"] for x in row(panel, "15c1")["raw"]} == {"GIVMI1N"}
    assert row(panel, "15c2")["raw"][0]["path"].endswith("routeDesignatorToNextElement/routeDesignator")
    assert [x["text"] for x in row(panel, "15c5", "DCT")["raw"]] == ["DIRECT"] * 2


def test_the_decoding_is_identical_for_both_formats(testdata):
    fpl = decode.build_panel(parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl"))
    fixm = decode.build_panel(parse_fixm(testdata / "fixm/EDDM-EDDL_UFO001_FFP.xml"))
    for item in ("7a", "8a", "8b", "9b", "9c", "10a", "10b", "13a", "13b", "15a", "15b", "15c1", "15c2", "15c7",
                 "16a", "16b", "16c", "PBN", "DAT", "SUR", "REG", "CODE", "OPR", "ORGN", "PER", "RMK"):
        assert row(fpl, item)["meaning"] == row(fixm, item)["meaning"], item
        assert row(fpl, item)["present"] and row(fixm, item)["present"], item


def test_estimated_toc_tod_points_are_not_counted_as_route_points(testdata):
    navdata = Navdata()
    for name in ("mini_navdata.json", "test_airports.json"):
        navdata.add_json_file(testdata / "navdata" / name)
    model = estimate_profile(parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl", navdata))
    assert len(model.points) == 19
    panel = decode.build_panel(model)
    assert row(panel, "15c")["meaning"] == ["17 route points, 6 written as en-route significant points"]
    assert row(panel, "15c5", "DCT")["meaning"] == ["2 direct segment(s)"]
    assert raw_text(row(panel, "15c5", "DCT")) == "DCT DCT"


def test_fixm_only_rows_are_filled_for_fixm_and_absent_for_fpl2012(case1):
    fpl, fixm = case1
    only = {r["label"]: r for r in rows_of(fixm, "fixm_only")}
    assert raw_text(only["GUFI"]) == "4322102a-a540-4604-baa0-564ff3002a3f"
    assert raw_text(only["IATA flight designator"]) in ("1234 UFO", "UFO 1234") or "UFO" in raw_text(only["IATA flight designator"])
    assert raw_text(only["takeoffMass"]) == "57157.0 KG"
    assert "TOP_OF_CLIMB" in raw_text(only["TOP_OF_CLIMB / TOP_OF_DESCENT"])
    assert only["4D trajectory (position/altitude/time/met per point)"]["raw_more"] > 0     # long lists are cut
    assert not any(r["present"] for r in rows_of(fpl, "fixm_only"))


def test_every_raw_field_is_shown_in_exactly_one_row(testdata, case1):
    fixm_model = parse_fixm(testdata / "fixm/EDDM-EDDL_UFO001_FFP.xml")
    panel = case1[1]
    shown = sum(len(r["raw"]) + r["raw_more"] for g in panel["decoded"] for r in g["rows"])
    assert shown == len(fixm_model.raw_fields)
    assert [g["id"] for g in panel["decoded"]][-1] == "other"
    other = {r["label"] for r in rows_of(panel, "other")}
    assert other == {"flightPlanOriginator/contact/onlineContact/linkage",
                     "flightPlanOriginator/contact/onlineContact/network/type"}      # core fields without a mapping row
    fpl_model = parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl")
    fpl = case1[0]
    assert f"{raw_text(row(fpl, '10a'))}/{raw_text(row(fpl, '10b'))}" == fpl_model.raw_fields["item10"]["value"]
    assert raw_text(row(fpl, "13a")) + raw_text(row(fpl, "13b")) == fpl_model.raw_fields["item13"]["value"]
    assert (f"{raw_text(row(fpl, '16a'))}{raw_text(row(fpl, '16b'))} {raw_text(row(fpl, '16c'))}"
            == fpl_model.raw_fields["item16"]["value"])
    assert " ".join([raw_text(row(fpl, "15a")) + raw_text(row(fpl, "15b")), raw_text(row(fpl, "15c"))]) \
        == fpl_model.raw_fields["item15"]["value"]
    for key, entry in fpl_model.raw_fields.items():
        if key.startswith("item18/"):
            assert raw_text(row(fpl, key.split("/")[1])) == entry["value"]


def test_every_code_in_the_test_data_is_in_the_decode_tables(testdata):
    paths = [*(testdata / "fpl2012").rglob("*.fpl"), *(testdata / "fixm").rglob("*.xml"), *FIXTURES.glob("*.fpl"),
             *FIXTURES.glob("*.xml")]
    navdata = Navdata().add_json_file(testdata / "navdata/test_fictitious_navdata.json")
    checked = 0
    for path in paths:
        try:
            model = parse_fpl2012(path, navdata) if path.suffix == ".fpl" else parse_fixm(path, navdata)
        except Exception:
            continue                                                     # malformed files are not decoded
        for group in decode.build_decoded(model):
            for r in group["rows"]:
                assert not any("not in the decode table" in line or line.endswith(" - ?") for line in r["meaning"]), \
                    (path.name, r["item"], r["meaning"])
        checked += 1
    assert checked > 15


# ---------------------------------------------------------------- summary

def test_summary_is_readable_and_equal_for_both_formats(testdata):
    navdata = Navdata()
    for name in ("mini_navdata.json", "test_airports.json"):
        navdata.add_json_file(testdata / "navdata" / name)
    fpl = {r["label"]: r["value"] for r in decode.build_summary(parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl", navdata))}
    fixm = {r["label"]: r["value"] for r in decode.build_summary(parse_fixm(testdata / "fixm/EDDM-EDDL_UFO001_FFP.xml"))}
    assert fpl["Route"] == fixm["Route"] == "EDDM to EDDL"
    for label in ("Operator", "Flight rules / type", "EOBT", "Cruise", "Filed total EET", "Equipment", "Remarks", "Warnings"):
        assert fpl[label] == fixm[label], label
    assert fixm["Flight rules / type"] == "IFR, Scheduled air service"
    assert fixm["Cruise"] == "395 kt true airspeed (732 km/h), FL320 (32000 ft, 9754 m)"
    assert fixm["EOBT"] == "2024-06-20 00:00 UTC" and fixm["Filed total EET"] == "0:53 h"
    assert fixm["Aircraft"] == "1 x A319 (medium wake turbulence)" and fpl["Aircraft"] == "A319 (medium wake turbulence)"
    assert fpl["Alternates"] == "EDDG" and fixm["Alternates"] == "EDDG"
    assert fpl["Path"].startswith("N0395F320 GIVMI1N GIVMI Y101") and fixm["Path"].startswith("DM060 DM063 GIVMI")
    assert "A1" not in fixm["Equipment"] and "RNAV 10" in fixm["Equipment"] and fixm["Equipment"].endswith("surveillance B1 H")


def test_summary_of_a_zzzz_flight_shows_names_and_the_warning_count():
    model = parse_fpl2012(FIXTURES / "eet_and_capabilities.fpl")
    summary = {r["label"]: r["value"] for r in decode.build_summary(model)}
    assert summary["Route"] == "ZZZZ to ZZZZ"
    assert summary["Warnings"] == str(len(model.warnings)) and len(model.warnings) > 0
    assert "Alternates" in summary and summary["Alternates"] == "none"


# ---------------------------------------------------------------- items 15, 18, 19 details

def test_speed_and_level_changes_are_decoded_in_both_formats(testdata):
    navdata = Navdata().add_json_file(testdata / "navdata/test_fictitious_navdata.json")
    fpl = decode.build_panel(parse_fpl2012(testdata / "fpl2012/edge/e03_speed_level_change.fpl", navdata))
    fixm = decode.build_panel(parse_fixm(FIXTURES / "e03_speed_level_change.xml"))
    for panel in (fpl, fixm):
        points = row(panel, "15c3/4")["meaning"]
        assert "ZZBBB - from here on: 420 kt true airspeed (778 km/h), FL310 (31000 ft, 9449 m)" in points
        assert "ZZAAA" in points
    assert raw_text(row(fpl, "15c3/4")) == "ZZAAA ZZBBB/N0420F310 ZZCCC"
    assert {x["text"] for x in row(fixm, "15c3/4")["raw"]} >= {"ZZBBB", "ZZAAA"}
    assert any(x["path"].endswith("routeChange/level/level/flightLevel") and x["text"] == "310 FL" for x in row(fixm, "15c3/4")["raw"])


def test_vfr_change_truncation_and_cruise_climb_rows(testdata):
    fpl = parse_fpl2012("(FPL-TST1-YS\n-A320/M-S/S\n-ZZZZ1200\n-N0400F250 5100N00300E VFR 5200N00300E C/5300N00300E/M082F350F390 T\n"
                        "-ZZZZ0300\n-DEP/5000N00300E DEST/5800N00300E DOF/261215)")
    panel = decode.build_panel(fpl)
    assert raw_text(row(panel, "15c5", "VFR/IFR change")) == "VFR"
    assert raw_text(row(panel, "15c5", "Truncation `T`")) == "T"
    assert row(panel, "15c5", "Truncation `T`")["meaning"] == ["Route truncated"]
    assert row(panel, "8a")["meaning"] == ["Y - IFR first, then VFR (change on the route)"]
    assert row(panel, "13a")["meaning"] == ["ZZZZ - no ICAO location indicator: the name/position is given in Item 18; position 50.0000, 3.0000"]
    cruise_climb = decode.build_panel(parse_fixm(FIXTURES / "cruise_climb.xml"))
    assert row(cruise_climb, "15c6")["meaning"][0].startswith("At TSTAA: cruise climb 420 kt")
    assert "from FL310" in row(cruise_climb, "15c6")["meaning"][0] and "to FL390" in row(cruise_climb, "15c6")["meaning"][0]
    assert row(cruise_climb, "15c6")["meaning"][1].endswith("and above (not drawn)")


def test_item18_capability_keys_and_eet_are_decoded():
    fpl = decode.build_panel(parse_fpl2012(FIXTURES / "eet_and_capabilities.fpl"))
    fixm = decode.build_panel(parse_fixm(FIXTURES / "capabilities.xml"))
    assert row(fpl, "STS")["meaning"] == [
        "HOSP - Medical flight declared by medical authorities", "HEAD - Flight with Head of State status"]
    for panel in (fpl, fixm):
        assert row(panel, "STS")["meaning"][0].startswith("HOSP") and row(panel, "SEL")["meaning"] == ["ABCD"]
        assert row(panel, "COM")["meaning"] == ["Other communication capabilities: TCAS"]
        assert row(panel, "NAV")["meaning"] == ["Other navigation capabilities: GPSRNAV"]
    assert raw_text(row(fixm, "STS")) == "HOSP HEAD" and raw_text(row(fixm, "SEL")) == "ABCD"
    eet = row(fpl, "EET")["meaning"]
    assert eet[0] == "FIR/region EHAA: 0:20 h after take-off" and eet[2] == "longitude -30.0: 1:05 h after take-off"
    assert raw_text(row(fpl, "EET")).startswith("EHAA0020 TSTBB0045 30W0105")
    assert row(fixm, "10b")["meaning"] == ["S - Mode S with pressure altitude and aircraft identification"]
    assert raw_text(row(fixm, "19e")) == "L"                       # survival content has its Item 19 row


def test_item19_is_split_into_its_rows_for_fpl2012():
    fpl = parse_fpl2012("(FPL-TST1-IS\n-A320/M-S/S\n-ZZZZ1200\n-N0400F250 DCT 5100N00300E\n-ZZZZ0300\n"
                        "-DEP/5000N00300E DEST/5800N00300E DOF/261215\n-E/0245 P/002 R/VE S/M J/L D/2 028 C YELLOW A/WHITE N/NIL C/SMITH)")
    panel = decode.build_panel(fpl)
    assert {i: raw_text(row(panel, i)) for i in ("19a", "19b", "19c", "19d", "19e", "19f", "19g", "19h", "19i")} == {
        "19a": "0245", "19b": "002", "19c": "VE", "19d": "M", "19e": "L", "19f": "2 028 C YELLOW",
        "19g": "WHITE", "19h": "NIL", "19i": "SMITH"}
    assert row(panel, "19a")["help"] == "Endurance (HHMM)"


# ---------------------------------------------------------------- API

def test_api_returns_the_panel_for_both_formats():
    app.config["TESTING"] = True
    with app.test_client() as client:
        for path in ("testdata/fpl2012/EDDM-EDDL_UFO001.fpl", "testdata/fixm/EDDM-EDDL_UFO001_FFP.xml"):
            with open(path, "rb") as source:
                response = client.post("/api/parse", data={"slot": "A", "file": (BytesIO(source.read()), "x")},
                                       content_type="multipart/form-data")
            panel = response.get_json()["panel"]
            assert panel["summary"][0] == {"label": "Flight", "value": panel["summary"][0]["value"]}
            assert [g["id"] for g in panel["decoded"]][:4] == ["items7-16", "item18", "item19", "fixm_only"]
        html = client.get("/").get_data(as_text=True)
    for needle in ('role="tablist"', 'id="tabSummary"', 'id="tabDecoded"', 'id="panelSummary"', 'id="panelDecoded"'):
        assert needle in html
