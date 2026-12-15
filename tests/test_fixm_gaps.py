"""FIXM parser gaps: routeText, flightRulesChange, truncation, cruise climb, EET, ZZZZ aerodromes, SSR code.

Also the checks that both parsers fill the same model fields: capabilities, Item 18 EET/, routeChange speed/level.
Synthetic fixtures live in tests/fixtures/ (never in testdata/).
"""
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest

from app import app
from fpv.geo import FT_M, KT_MPS, NM_M, destination_point
from fpv.navdata import Navdata
from fpv.parse_fixm import parse_fixm
from fpv.parse_fpl2012 import parse_fpl2012
from fpv.profile import estimate_profile
from fpv.scene import build_scene

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_text(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def parse(name, navdata=None):
    return parse_fixm(FIXTURES / name, navdata)


@pytest.fixture
def navdata(testdata):
    nav = Navdata()
    for name in ("mini_navdata.json", "test_airports.json"):
        nav.add_json_file(testdata / "navdata" / name)
    return nav


# ---------------------------------------------------------------- ORGN (reference file change)

def test_orgn_is_the_originator_name_not_the_aftn_linkage(testdata):
    fpl = parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl")
    fixm = parse_fixm(testdata / "fixm/EDDM-EDDL_UFO001_FFP.xml")
    assert fpl.raw_fields["item18/ORGN"]["value"] == "UFO"
    assert fixm.raw_fields["flightPlanOriginator/name"]["value"] == "UFO"
    assert fpl.identification.originator == fixm.identification.originator == "UFO"


# ---------------------------------------------------------------- routeText

def test_route_text_without_elements_goes_through_the_item15_resolver(testdata, navdata):
    model = parse("route_text_only.xml", navdata)
    reference = parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl", navdata)
    assert model.route_text == "GIVMI1N GIVMI Y101 INBED DCT REKDI DCT LOHRE Z850 ADEMI T854 DOMUX DOMUX2G"
    assert model.route_from_text and model.source_format == "FIXM"
    assert [p.name for p in model.points] == [p.name for p in reference.points]
    assert len(model.points) == 17
    assert [p.filed for p in model.points] == [p.filed for p in reference.points]
    assert [(p.segment_to_next.get("type"), p.segment_to_next.get("designator")) for p in model.points][:2] == [
        ("SID", "GIVMI1N"), ("AIRWAY", "Y101")]
    assert model.points[-2].segment_to_next == {"type": "STAR", "designator": "DOMUX2G"}
    # no trajectory: no altitude, no time, everything flagged as unknown
    assert all(p.alt_m is None and p.time_utc is None for p in model.points)
    assert all(p.alt_is_estimated and p.time_is_estimated for p in model.points)
    # cruise comes from routeInformation, the text has no speed/level group, and that is not a warning
    assert model.cruise.speed_mps == pytest.approx(395 * KT_MPS, abs=0.01) and model.cruise.level_raw == "F320"
    assert not any("speed/level group" in w for w in model.warnings)
    assert any("route text but no trajectory" in w for w in model.warnings)
    assert model.total_eet_s == 53 * 60


def test_route_text_with_a_leading_speed_level_group_and_truncation(navdata):
    text = fixture_text("route_text_only.xml")
    text = text.replace("<fx:cruisingLevel><fb:flightLevel uom=\"FL\">320</fb:flightLevel></fx:cruisingLevel>\n", "")
    text = text.replace("<fx:cruisingSpeed uom=\"KT\">395.0</fx:cruisingSpeed>\n", "")
    text = text.replace(">GIVMI1N", ">N0420F340 GIVMI1N").replace("DOMUX DOMUX2G", "DOMUX T")
    model = parse_fixm(text.encode("utf-8"), navdata)
    assert model.truncated and model.points[-1].name == "DOMUX"
    assert model.cruise.speed_raw == "N0420" and model.cruise.level_raw == "F340"      # fallback from the text


def test_route_text_with_elements_is_only_stored_and_navdata_not_needed():
    def forbidden():
        raise AssertionError("navdata must not be loaded when the file has trajectory elements")

    model = parse("route_text_with_elements.xml", forbidden)
    assert model.route_text == "TSTAA DCT TSTBB DCT TSTCC"
    assert [p.name for p in model.points] == ["TSTAA", "TSTBB"] and not model.route_from_text
    assert model.points[0].alt_m == pytest.approx(30000 * FT_M) and not model.points[0].alt_is_estimated


def test_route_from_text_draws_sid_star_as_unresolved_in_the_scene(navdata):
    scene = build_scene(parse("route_text_only.xml", navdata))
    styles = [run["style"] for run in scene["runs"]]
    assert styles[0] == "dotted" and styles[-1] == "dotted"
    assert set(styles[1:-1]) == {"dashed"}


def test_api_resolves_a_route_text_only_fixm_with_the_server_navdata():
    app.config["TESTING"] = True
    with app.test_client() as client:
        response = client.post("/api/parse", content_type="multipart/form-data", data={
            "slot": "A", "file": (BytesIO((FIXTURES / "route_text_only.xml").read_bytes()), "t.xml")})
    data = response.get_json()
    assert response.status_code == 200
    assert [p["name"] for p in data["model"]["points"]][:3] == ["EDDM", "GIVMI", "ERNAS"]
    assert data["model"]["route_from_text"] is True


# ---------------------------------------------------------------- flightRulesChange

def test_flight_rules_change_goes_into_change_rules():
    model = parse("flight_rules_change.xml")
    assert [p.change for p in model.points] == [None, {"rules": "VFR"}, None]
    assert model.route_changes == [{"at": "TSTBB", "index": 1, "rules": "VFR"}]
    assert not model.warnings


def test_unknown_flight_rules_value_is_kept_with_a_warning():
    text = fixture_text("flight_rules_change.xml").replace(">VFR<", ">XYZ<")
    model = parse_fixm(text.encode("utf-8"))
    assert model.points[1].change == {"rules": "XYZ"}
    assert any("flightRulesChange" in w for w in model.warnings)


# ---------------------------------------------------------------- routeTruncationIndicator

def test_route_truncation_indicator_sets_truncated():
    model = parse("route_truncation.xml")
    assert model.truncated is True and [p.name for p in model.points] == ["TSTAA", "TSTBB"]
    assert parse("flight_rules_change.xml").truncated is False


def test_unknown_truncation_indicator_value_is_a_warning_not_a_truncation():
    model = parse_fixm(fixture_text("route_truncation.xml").replace("ROUTE_TRUNCATION", "OTHER").encode("utf-8"))
    assert model.truncated is False and any("routeTruncationIndicator" in w for w in model.warnings)


# ---------------------------------------------------------------- cruiseClimbStart

def test_cruise_climb_is_parsed_into_change_with_a_warning_and_not_drawn():
    model = parse("cruise_climb.xml")
    first, second = (p.change["cruise_climb"] for p in model.points)
    assert first == {
        "speed_raw": "420 KT", "speed_mps": pytest.approx(420 * KT_MPS, abs=0.01),
        "lower_level_m": pytest.approx(31000 * FT_M), "upper_level_m": pytest.approx(39000 * FT_M),
    }
    assert second == {
        "speed_raw": "0.82 MACH", "speed_mach": 0.82, "lower_level_m": pytest.approx(35000 * FT_M),
        "upper_at_or_above": True,
    }
    assert model.warnings == ["Cruise climb at TSTAA is not drawn.", "Cruise climb at TSTBB is not drawn."]
    # the route itself is unchanged: both points are normal resolved points
    assert all(p.resolved for p in model.points) and [p.alt_m for p in model.points] == [None, None]
    assert [c["index"] for c in model.route_changes] == [0, 1]


# ---------------------------------------------------------------- estimatedElapsedTime

def test_estimated_elapsed_times_are_stored_next_to_the_total():
    model = parse("estimated_elapsed_time.xml")
    assert model.estimated_elapsed_times == [
        {"location_type": "region", "location": "EHAA", "elapsed_s": 20 * 60},
        {"location_type": "point", "location": "TSTBB", "elapsed_s": 45 * 60},
        {"location_type": "longitude", "location": "-30.0", "elapsed_s": 65 * 60},
    ]
    assert model.total_eet_s == 2 * 3600
    # also available in the flat "all fields" table
    assert model.raw_fields["routeTrajectoryGroup/desired/routeInformation/estimatedElapsedTime[1]/location/region"] \
        ["value"] == "EHAA"


# ---------------------------------------------------------------- ZZZZ aerodromes

def test_aerodromes_without_location_indicator_are_zzzz_with_name_and_position():
    model = parse("zzzz_aerodromes.xml")
    dep, dest = model.departure, model.destination
    assert (dep.aerodrome, dep.name, dep.lat, dep.lon) == ("ZZZZ", "TEST FIELD", 52.1, 4.2)
    lat, lon = destination_point(52.0, 4.0, 90.0, 60 * NM_M)
    assert (dest.aerodrome, dest.name) == ("ZZZZ", None)
    assert (dest.lat, dest.lon) == (pytest.approx(lat), pytest.approx(lon))
    assert any("magnetic variation ignored" in w for w in model.warnings)
    assert dest.alternates == ["ZZZZ", "EHAM"]
    assert dest.alternates_info == [
        {"aerodrome": "ZZZZ", "name": "TEST ALTERNATE FIELD", "lat": 51.5, "lon": 5.5},
        {"aerodrome": "EHAM", "name": None, "lat": None, "lon": None},
    ]


def test_zzzz_fields_equal_the_fpl2012_dep_dest_handling():
    fpl = parse_fpl2012(
        "(FPL-ZZZ001-IS\n-A320/M-S/S\n-ZZZZ0900\n-N0400F300 DCT 5100N00300E\n-ZZZZ0030 ZZZZ EHAM\n"
        "-DEP/TEST FIELD 5206N00412E DEST/TSTVR090060 ALTN/TEST ALTERNATE FIELD 5130N00530E DOF/261215)",
        Navdata().add_dict({"points": {"TSTVR": {"type": "vor", "lat": 52.0, "lon": 4.0}}}),
    )
    fixm = parse("zzzz_aerodromes.xml")
    assert (fixm.departure.aerodrome, fixm.departure.name) == (fpl.departure.aerodrome, fpl.departure.name)
    assert (fixm.departure.lat, fixm.departure.lon) == (pytest.approx(fpl.departure.lat, abs=1e-3),
                                                         pytest.approx(fpl.departure.lon, abs=1e-3))
    assert (fixm.destination.lat, fixm.destination.lon) == (pytest.approx(fpl.destination.lat),
                                                             pytest.approx(fpl.destination.lon))
    assert fixm.destination.alternates == fpl.destination.alternates
    assert fixm.destination.alternates_info[0] == {**fpl.destination.alternates_info[0],
                                                   "lat": 51.5, "lon": 5.5}


def test_relative_point_without_any_position_is_unresolved_with_a_warning():
    text = fixture_text("zzzz_aerodromes.xml").replace("<fb:position><fb:pos>52.0 4.0</fb:pos></fb:position>", "")
    model = parse_fixm(text.encode("utf-8"))
    assert (model.destination.lat, model.destination.lon) == (None, None)
    assert any("relative point cannot be resolved" in w for w in model.warnings)


def test_aerodromes_with_location_indicator_are_unchanged(testdata):
    model = parse_fixm(testdata / "fixm/EDDM-EDDL_UFO001_FFP.xml")
    assert (model.departure.aerodrome, model.destination.aerodrome, model.destination.alternates) == (
        "EDDM", "EDDL", ["EDDG"])


# ---------------------------------------------------------------- SSR code

def test_ssr_code_in_both_formats(testdata):
    assert parse("ssr_code.xml").identification.ssr_code == "1234"
    with_ssr = parse_fpl2012("(FPL-SSR001/A1234-IS\n-A320/M-S/S\n-ZZZZ0900\n-N0400F300 DCT 5100N00300E\n"
                             "-ZZZZ0030\n-DEP/5000N00300E DEST/5800N00300E DOF/261215)")
    assert with_ssr.identification.ssr_code == "1234" and with_ssr.identification.callsign == "SSR001"
    assert parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl").identification.ssr_code is None
    assert parse_fixm(testdata / "fixm/EDDM-EDDL_UFO001_FFP.xml").identification.ssr_code is None


# ---------------------------------------------------------------- capabilities: one model for both formats

def test_case1_capabilities_are_identical_in_fpl2012_and_fixm(testdata):
    fpl = parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl")
    fixm = parse_fixm(testdata / "fixm/EDDM-EDDL_UFO001_FFP.xml")
    assert fpl.capabilities == fixm.capabilities
    caps = fixm.capabilities
    assert (caps.standard, caps.comm, caps.datalink) == (True, ["E2", "E3", "Y"], ["J1"])
    assert (caps.nav, caps.surveillance) == (["D", "F", "G", "I", "L", "O", "W", "X"], ["B1", "H"])
    assert (caps.pbn, caps.other_datalink, caps.other_surveillance) == (["A1", "B1", "C1", "D1", "O1", "S2"], "VM", "A2")
    assert (caps.other_comm, caps.other_nav, caps.selcal, caps.special_handling, caps.other) == (None, None, None, [], {})


def test_all_item18_capability_keys_are_mapped_to_the_same_fields_in_both_formats():
    fpl = parse_fpl2012(FIXTURES / "eet_and_capabilities.fpl")
    fixm = parse("capabilities.xml")
    survival = fixm.capabilities.other
    assert survival == {"survival/lifeJacketType": "L"}          # only content without a counterpart ends in `other`
    assert replace(fixm.capabilities, other={}) == fpl.capabilities
    caps = fpl.capabilities
    assert (caps.comm, caps.nav, caps.surveillance, caps.pbn) == (["Y"], ["D", "F", "G", "I", "R", "W"], ["S"], ["A1", "B1"])
    assert (caps.other_comm, caps.other_datalink, caps.other_nav, caps.other_surveillance) == (
        "TCAS", "VM", "GPSRNAV", "A2")
    assert (caps.special_handling, caps.selcal, caps.other) == (["HOSP", "HEAD"], "ABCD", {})


# ---------------------------------------------------------------- Item 18 EET/ (FPL2012)

def test_fpl2012_eet_entries_are_parsed_like_the_fixm_side():
    model = parse_fpl2012(FIXTURES / "eet_and_capabilities.fpl")
    assert model.estimated_elapsed_times == [
        {"location_type": "region", "location": "EHAA", "elapsed_s": 20 * 60},
        {"location_type": "point", "location": "TSTBB", "elapsed_s": 45 * 60},
        {"location_type": "longitude", "location": "-30.0", "elapsed_s": 65 * 60},
        {"location_type": "point", "location": "52.0 5.0", "elapsed_s": 70 * 60},
        {"location_type": "point", "location": "52.5 5.0", "elapsed_s": 75 * 60},
        {"location_type": "region", "location": "EDDF", "elapsed_s": 80 * 60},
    ]
    assert model.estimated_elapsed_times[:3] == parse("estimated_elapsed_time.xml").estimated_elapsed_times
    invalid = [w for w in model.warnings if "EET/" in w]
    assert len(invalid) == 2 and "ABCD2475" in invalid[0] and "12345" in invalid[1]
    assert model.raw_fields["item18/EET"]["value"].startswith("EHAA0020 TSTBB0045")


def test_fixm_position_in_an_elapsed_time_equals_the_fpl2012_coordinate():
    text = fixture_text("estimated_elapsed_time.xml").replace(
        "<fb:designatedPoint><fb:designator>TSTBB</fb:designator></fb:designatedPoint>",
        "<fb:position><fb:pos>52 5.0</fb:pos></fb:position>",
    )
    assert parse_fixm(text.encode("utf-8")).estimated_elapsed_times[1] == {
        "location_type": "point", "location": "52.0 5.0", "elapsed_s": 45 * 60}


def test_fpl2012_without_eet_has_no_entries(testdata):
    assert parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl").estimated_elapsed_times == []


# ---------------------------------------------------------------- routeChange speed and level (FIXM)

@pytest.fixture
def e03_pair(testdata):
    nav = Navdata().add_json_file(testdata / "navdata/test_fictitious_navdata.json")
    return parse_fpl2012(testdata / "fpl2012/edge/e03_speed_level_change.fpl", nav), parse("e03_speed_level_change.xml")


def test_e03_fixm_route_change_equals_the_fpl2012_change(e03_pair):
    fpl, fixm = e03_pair
    assert [p.name for p in fixm.points] == [p.name for p in fpl.points]
    assert [p.role for p in fixm.points] == [p.role for p in fpl.points]
    (fpl_change,), (fixm_change,) = fpl.route_changes, fixm.route_changes
    assert (fixm_change["at"], fixm_change["index"]) == (fpl_change["at"], fpl_change["index"]) == ("ZZBBB", 2)
    assert set(fixm_change) == set(fpl_change)
    assert fixm_change["level_raw"] == fpl_change["level_raw"] == "F310"
    assert fixm_change["level_m"] == pytest.approx(31000 * FT_M) == pytest.approx(fpl_change["level_m"])
    assert fixm_change["speed_mps"] == pytest.approx(420 * KT_MPS) == pytest.approx(fpl_change["speed_mps"])
    assert [p.change for p in fixm.points if p.change] == [fixm.points[2].change]
    assert (fixm.cruise.level_raw, fixm.cruise.level_m) == (fpl.cruise.level_raw, pytest.approx(fpl.cruise.level_m))
    assert fixm.cruise.speed_mps == pytest.approx(fpl.cruise.speed_mps)
    assert not fixm.warnings


def test_e03_fixm_changes_drive_the_same_estimated_profile_as_fpl2012(e03_pair):
    """profile.py only reads points, changes, cruise and the aerodromes: feed it the FIXM structure."""
    fpl, fixm = e03_pair
    from_fpl = estimate_profile(fpl)
    from_fixm = estimate_profile(replace(fixm, source_format="FPL2012"))
    def summary(model):
        return [(p.name, p.estimated_properties, p.alt_m, p.along_route_m) for p in model.points]
    assert summary(from_fixm) == [
        (name, props, pytest.approx(alt), pytest.approx(along, abs=1.0)) for name, props, alt, along in summary(from_fpl)]
    (peak,) = [p for p in from_fixm.points if p.source == "estimated"]
    assert peak.estimated_properties == ["TOP_OF_CLIMB", "TOP_OF_DESCENT"]
    assert 25000 * FT_M < peak.alt_m < 31000 * FT_M       # only reached because the level changes to F310


def test_route_change_units_levels_and_speeds_are_converted():
    model = parse("route_change_units.xml")
    changes = [p.change for p in model.points]
    assert changes[0] == {
        "speed_raw": "0.78 MACH", "speed_mach": 0.78, "level_raw": "A100", "level_m": pytest.approx(10000 * FT_M)}
    assert changes[1] == {
        "speed_raw": "750 KM_H", "speed_mps": pytest.approx(750 / 3.6), "level_raw": "M0910", "level_m": 9100.0}
    assert changes[2] == {"level_raw": "F350", "level_m": pytest.approx(35000 * FT_M)}          # level only
    assert [(c["at"], c["index"]) for c in model.route_changes] == [("TSTAA", 0), ("TSTBB", 1), ("TSTCC", 2), ("TSTDD", 3)]


def test_route_change_with_attain_activation_and_unusable_unit_warns():
    model = parse("route_change_units.xml")
    assert model.points[3].change == {
        "level_raw": "F390", "level_m": pytest.approx(39000 * FT_M), "level_activation": "PLAN_TO_ATTAIN"}
    assert any("TSTDD" in w and "attained" in w for w in model.warnings)
    assert any("Speed change at TSTDD" in w and "FURLONG" in w for w in model.warnings)
    assert len(model.warnings) == 2


def test_route_change_speed_level_coexists_with_cruise_climb_and_rules_change():
    text = fixture_text("flight_rules_change.xml").replace(
        "<fx:flightRulesChange>VFR</fx:flightRulesChange>",
        "<fx:flightRulesChange>VFR</fx:flightRulesChange>"
        "<fx:routeChange><fx:speed><fx:speed uom=\"KT\">250</fx:speed></fx:speed></fx:routeChange>",
    )
    model = parse_fixm(text.encode("utf-8"))
    assert model.points[1].change == {"rules": "VFR", "speed_raw": "250 KT", "speed_mps": pytest.approx(250 * KT_MPS)}
