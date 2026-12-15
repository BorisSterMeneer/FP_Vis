"""Tests for the FPL2012 parser, driven by testdata/expected_results.json and testdata/README.md."""
import pytest

from fpv.errors import FlightPlanParseError
from fpv.geo import FT_M, KT_MPS
from fpv.model import point_label
from fpv.navdata import Navdata
from fpv.parse_fpl2012 import parse_fpl2012, parse_item18
from fpv.route import parse_coordinate, parse_speed_level, tokenize_route

TOLERANCE = 1e-6


def nav(testdata, *names):
    navdata = Navdata()
    for name in names:
        navdata.add_json_file(testdata / "navdata" / name)
    return navdata


def parse_case(testdata, case):
    navdata = Navdata().add_json_file(testdata / case["navdata"])
    return parse_fpl2012(testdata / case["file"], navdata)


def resolved_names(model):
    """Names of resolved points; ZZZZ aerodromes become ZZZZ(DEP)/ZZZZ(DEST) by role, as in expected_results.json."""
    suffix = {"departure": "(DEP)", "destination": "(DEST)"}
    return [
        p.name + suffix[p.role] if p.name == "ZZZZ" else p.name
        for p in model.points
        if p.resolved
    ]


def airway_expanded(model):
    """Points added by airway expansion, per airway designator (checked against both via_airway and segments)."""
    result = {}
    for p in model.points:
        if p.via_airway:
            result.setdefault(p.via_airway, []).append(p.name)
    by_segments = {}
    for previous, p in zip(model.points, model.points[1:]):
        a, b = previous.segment_to_next, p.segment_to_next
        if a.get("type") == "AIRWAY" and b == a:
            by_segments.setdefault(a["designator"], []).append(p.name)
    assert result == by_segments
    return result


def point(model, name):
    return next(p for p in model.points if p.name == name)


def by_role(model, role):
    return [p for p in model.points if p.role == role]


def check_endpoints(model, case):
    (dep,) = by_role(model, "departure")
    (dest,) = by_role(model, "destination")
    assert (dep.lat, dep.lon) == (case["dep_zzzz"]["lat"], case["dep_zzzz"]["lon"])
    assert (dest.lat, dest.lon) == (case["dest_zzzz"]["lat"], case["dest_zzzz"]["lon"])
    assert (model.departure.lat, model.departure.lon) == (dep.lat, dep.lon)
    assert (model.destination.lat, model.destination.lon) == (dest.lat, dest.lon)
    assert [p.role for p in model.points[1:-1]] == ["enroute"] * (len(model.points) - 2)


# ---------------------------------------------------------------- case 1 (README)

@pytest.fixture
def case1(testdata):
    return parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl", nav(testdata, "mini_navdata.json"))


def test_case1_item15_cruise(case1):
    assert case1.cruise.speed_raw == "N0395"
    assert case1.cruise.speed_mps == pytest.approx(395 * KT_MPS)
    assert case1.cruise.level_raw == "F320"
    assert case1.cruise.level_m == pytest.approx(32000 * FT_M)
    assert case1.route_text.startswith("N0395F320 GIVMI1N GIVMI Y101")


def test_case1_reconstructed_path_has_17_points(case1):
    assert [p.name for p in case1.points] == [
        "EDDM", "GIVMI", "ERNAS", "TALAL", "ERMEL", "INBED", "REKDI", "LOHRE", "TEKTU", "SOGMI",
        "ARPEG", "BADGO", "ABILU", "ADEMI", "INBAX", "DOMUX", "EDDL",
    ]
    assert all(p.resolved for p in case1.points)
    assert case1.warnings == ["PBN/ filed without R in item 10a"]


def test_case1_airway_expansion(case1):
    assert airway_expanded(case1) == {
        "Y101": ["ERNAS", "TALAL", "ERMEL"],
        "Z850": ["TEKTU", "SOGMI", "ARPEG", "BADGO", "ABILU"],
        "T854": ["INBAX"],
    }
    for name in ("ERNAS", "TALAL", "ERMEL"):
        assert (point(case1, name).filed, point(case1, name).via_airway) == (False, "Y101")
    # entry/exit points and DCT points are written in Item 15
    for name in ("EDDM", "GIVMI", "INBED", "REKDI", "LOHRE", "ADEMI", "DOMUX", "EDDL"):
        assert point(case1, name).filed and point(case1, name).via_airway is None


def test_case1_roles_and_labels(case1):
    assert [p.role for p in case1.points] == ["departure"] + ["enroute"] * 15 + ["destination"]
    assert [point_label(p) for p in case1.points[:2]] == ["EDDM", "GIVMI"]


def test_case1_sid_and_star_are_not_expanded(case1):
    assert case1.points[0].segment_to_next == {"type": "SID", "designator": "GIVMI1N"}
    assert case1.points[-2].name == "DOMUX"
    assert case1.points[-2].segment_to_next == {"type": "STAR", "designator": "DOMUX2G"}
    assert len([p for p in case1.points if p.name in ("DM060", "DM063", "BAM")]) == 0


def test_case1_other_items(case1):
    assert case1.identification.callsign == "UFO001"
    assert case1.identification.registration == "AAAAAA"
    assert case1.identification.aircraft_address == "000000"
    assert case1.identification.operator == "UFO"
    assert (case1.flight_rules, case1.flight_type) == ("I", "S")
    assert (case1.aircraft.type, case1.aircraft.count, case1.aircraft.wake_category) == ("A319", None, "M")
    assert case1.aircraft.approach_category == "C"
    assert case1.departure.aerodrome == "EDDM"
    assert case1.departure.eobt.isoformat() == "2024-06-20T00:00:00+00:00"
    assert case1.destination.aerodrome == "EDDL"
    assert case1.destination.alternates == ["EDDG"]
    assert case1.total_eet_s == 53 * 60
    assert case1.capabilities.standard
    assert case1.capabilities.comm == ["E2", "E3", "Y"]
    assert case1.capabilities.datalink == ["J1"]
    assert case1.capabilities.nav == ["D", "F", "G", "I", "L", "O", "W", "X"]
    assert case1.capabilities.surveillance == ["B1", "H"]    # codes are stored sorted (also on the FIXM side)
    assert case1.capabilities.pbn == ["A1", "B1", "C1", "D1", "O1", "S2"]
    assert case1.capabilities.other_datalink == "VM"
    assert case1.capabilities.other_surveillance == "A2"
    assert case1.capabilities.other == {}
    assert case1.remarks == "TCAS EQUIPPED"


def test_case1_without_navdata_gives_unresolved_points_and_warnings(testdata):
    model = parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl")
    assert not any(p.resolved for p in model.points)
    assert any("Unknown point GIVMI" in w for w in model.warnings)


# ---------------------------------------------------------------- edge cases

@pytest.mark.parametrize("key", ["e01_airway_forward", "e02_airway_reverse"])
def test_airway_expansion_in_both_directions(key, testdata, expected):
    case = expected[key]
    model = parse_case(testdata, case)
    assert resolved_names(model) == case["resolved"]
    assert airway_expanded(model) == case["airway_expanded"]
    for name in case["airway_expanded"]["Y999"]:
        assert (point(model, name).filed, point(model, name).via_airway) == (False, "Y999")
    for p in model.points:
        if p.name not in case["airway_expanded"]["Y999"]:
            assert p.filed and p.via_airway is None
    assert len(model.warnings) == case["warnings"]
    check_endpoints(model, case)


def test_zzzz_aerodromes_are_labelled_by_role(testdata, expected):
    model = parse_case(testdata, expected["e01_airway_forward"])
    assert [point_label(p) for p in (model.points[0], model.points[-1])] == ["ZZZZ (DEP)", "ZZZZ (DEST)"]
    assert [p.role for p in model.points] == ["departure"] + ["enroute"] * 4 + ["destination"]


def test_e03_speed_level_change(testdata, expected):
    case = expected["e03_speed_level_change"]
    model = parse_case(testdata, case)
    assert model.cruise.speed_mps / KT_MPS == pytest.approx(case["initial"]["speed_kt"], abs=0.01)
    assert model.cruise.level_m / FT_M == pytest.approx(case["initial"]["level_ft"], abs=0.5)
    (expected_change,) = case["changes"]
    (change,) = model.route_changes
    assert change["at"] == expected_change["at"]
    assert change["speed_mps"] / KT_MPS == pytest.approx(expected_change["speed_kt"], abs=0.01)
    assert change["level_m"] / FT_M == pytest.approx(expected_change["level_ft"], abs=0.5)
    assert point(model, expected_change["at"]).change["level_raw"] == "F310"
    assert len(model.warnings) == case["warnings"]


def test_e04_bearing_distance(testdata, expected):
    case = expected["e04_bearing_distance"]
    derived = case["derived_point"]
    model = parse_case(testdata, case)
    result = point(model, derived["token"])
    assert result.resolved and result.kind == "coordinate"
    assert result.lat == pytest.approx(derived["lat"], abs=derived["tolerance_deg"])
    assert result.lon == pytest.approx(derived["lon"], abs=derived["tolerance_deg"])
    for text in case["warnings_contain"]:
        assert any(text in warning for warning in model.warnings)


def test_e05_duplicate_name_picks_closest_to_previous_point(testdata, expected):
    case = expected["e05_duplicate_name"]
    model = parse_case(testdata, case)
    for name, coordinate in case["chosen"].items():
        chosen = point(model, name)
        assert (chosen.lat, chosen.lon) == (coordinate["lat"], coordinate["lon"])


def test_e06_unknown_point_gives_warning_and_gap(testdata, expected):
    case = expected["e06_unknown_point"]
    model = parse_case(testdata, case)
    assert resolved_names(model) == case["resolved"]
    unresolved = [p for p in model.points if not p.resolved]
    assert [p.name for p in unresolved] == case["unresolved"]
    assert unresolved[0].lat is None and unresolved[0].lon is None
    names = [p.name for p in model.points]
    gap = names.index(case["unresolved"][0])
    assert [names[gap - 1], names[gap + 1]] == case["gap_between"]
    assert any(case["unresolved"][0] in warning for warning in model.warnings)


def test_e07_ifr_to_vfr(testdata, expected):
    case = expected["e07_ifr_to_vfr"]
    model = parse_case(testdata, case)
    assert model.flight_rules == case["flight_rules"]
    assert model.route_changes == [
        {"at": case["rules_change"]["at"], "index": 2, "rules": case["rules_change"]["to"]}
    ]


def test_e08_truncated_route(testdata, expected):
    case = expected["e08_truncated"]
    model = parse_case(testdata, case)
    assert model.truncated is case["truncated"]
    assert resolved_names(model) == case["resolved"]
    assert by_role(model, "destination") == []
    assert model.points[-1].segment_to_next == {}
    # destination is only a marker (coordinates known, not a route point)
    assert (model.destination.lat, model.destination.lon) == (case["dest_zzzz"]["lat"], case["dest_zzzz"]["lon"])


def test_e09_metric_units(testdata, expected):
    case = expected["e09_metric_units"]
    model = parse_case(testdata, case)
    assert model.cruise.speed_mps == pytest.approx(case["initial"]["speed_mps"], abs=0.01)
    assert model.cruise.level_m == pytest.approx(case["initial"]["level_m"])
    assert (model.cruise.speed_raw, model.cruise.level_raw) == ("K0750", "S1000")


def test_e10_mach_is_kept_as_mach(testdata, expected):
    case = expected["e10_mach"]
    model = parse_case(testdata, case)
    assert model.cruise.speed_mach == pytest.approx(case["initial"]["mach"])
    assert model.cruise.speed_mps is None
    assert model.cruise.level_m / FT_M == pytest.approx(case["initial"]["level_ft"], abs=0.5)


def test_e11_coordinates_with_7_and_11_characters(testdata, expected):
    case = expected["e11_coordinates_7_and_11"]
    model = parse_case(testdata, case)
    coordinates = [(p.lat, p.lon) for p in model.points if p.kind == "coordinate"]
    assert coordinates == [tuple(c) for c in case["resolved_coords"]]
    assert all(p.source == "coordinate_in_route" for p in model.points if p.kind == "coordinate")
    assert len(model.warnings) == case["warnings"]


# ---------------------------------------------------------------- Amsterdam case

def test_a01_eham_lfpg_fpl2012_coordinate_route(testdata, expected):
    case = expected["a01_EHAM_LFPG"]
    navdata = Navdata().add_json_file(testdata / case["navdata"])  # airports only
    model = parse_fpl2012(testdata / case["fpl"], navdata)
    assert [(p.lat, p.lon) for p in model.points[1:-1]] == [tuple(c) for c in case["fpl_resolved_coords"]]
    first, last = model.points[0], model.points[-1]
    assert (first.role, last.role) == ("departure", "destination")
    for found, icao in ((first, "EHAM"), (last, "LFPG")):
        assert found.name == icao and found.resolved
        assert found.lat == pytest.approx(case["airports"][icao]["lat"], abs=TOLERANCE)
        assert found.lon == pytest.approx(case["airports"][icao]["lon"], abs=TOLERANCE)
    assert model.departure.elev_m == pytest.approx(case["airports"]["EHAM"]["elev_m"])
    assert model.destination.elev_m == pytest.approx(case["airports"]["LFPG"]["elev_m"])
    assert model.warnings == []
    assert all(p.segment_to_next == {"type": "DCT"} for p in model.points[:-1])
    assert (model.cruise.speed_raw, model.cruise.level_raw) == ("N0420", "F300")
    assert model.total_eet_s == 36 * 60
    assert model.destination.alternates == ["LFPO"]
    assert model.departure.eobt.isoformat() == "2026-12-15T09:00:00+00:00"


# ---------------------------------------------------------------- malformed input

def test_m01_missing_item16_names_the_item(testdata, expected):
    path = testdata / expected["m01_missing_item16"]["file"]
    with pytest.raises(FlightPlanParseError, match=r"Item 16 .*missing"):
        parse_fpl2012(path, nav(testdata, "test_fictitious_navdata.json"))


FPL = "(FPL-TST1-IS\n-A320/M-SDFG/S\n-EHAM0900\n-N0420F300 DCT 5200N00430E\n-LFPG0036\n-DOF/261215)"


def test_valid_minimal_fpl_parses():
    model = parse_fpl2012(FPL)
    assert model.identification.callsign == "TST1"
    assert [p.name for p in model.points] == ["EHAM", "5200N00430E", "LFPG"]
    assert any("EHAM" in w for w in model.warnings)  # no navdata for the airports


@pytest.mark.parametrize("broken,message", [
    (FPL.replace("-IS\n", "\n"), r"Item 8 .*missing"),
    (FPL.replace("-IS\n", "-QQ\n"), r"Item 8 .*malformed"),
    (FPL.replace("-A320/M", "-A320"), r"Item 9 .*"),
    (FPL.replace("-EHAM0900\n", ""), r"Item 13 .*missing"),
    (FPL.replace("-N0420F300 DCT 5200N00430E\n", "-DCT\n"), r"Item 15 .*malformed"),
    (FPL.replace("-N0420F300 DCT 5200N00430E\n", ""), r"Item 15 .*missing"),
    (FPL.replace("-DOF/261215", ""), r"Item 18 .*missing"),
    (FPL.replace("-TST1", "-"), r"Item 7"),
    ("(FPL-TST1-IS", r"Item 9 .*missing"),
    ("FPL-TST1", r"must start with '\(FPL'"),
    ("", r"must start with '\(FPL'"),
])
def test_item_validation_reports_the_item(broken, message):
    with pytest.raises(FlightPlanParseError, match=message):
        parse_fpl2012(broken)


def test_dash_inside_item18_remark_is_not_an_item_boundary():
    model = parse_fpl2012(FPL.replace("DOF/261215", "DOF/261215 RMK/NO-GO AREA"))
    assert model.remarks == "NO-GO AREA"


def test_item19_is_kept_in_raw_fields():
    model = parse_fpl2012(FPL.replace("DOF/261215)", "DOF/261215\n-E/0130 P/002 R/V)"))
    assert model.raw_fields["item19"] == {"value": "E/0130 P/002 R/V"}
    assert model.raw_fields["item18/DOF"] == {"value": "261215"}


# ---------------------------------------------------------------- Item 18 DEP/DEST/ALTN forms

def _zzzz(item18, navdata=None, item16="ZZZZ0100"):
    text = f"(FPL-TST1-IS\n-A320/M-S/S\n-ZZZZ1200\n-N0400F250 DCT 5400N00300E\n-{item16}\n-{item18})"
    return parse_fpl2012(text, navdata)


@pytest.mark.parametrize("item18,name", [
    ("DEP/5330N00300E DOF/261215", None),
    ("DEP/MY FIELD 5330N00300E DOF/261215", "MY FIELD"),
    ("DEP/5330N00300E DEST/5600N00300E DOF/261215", None),
])
def test_item18_dep_coordinate_forms(item18, name):
    model = _zzzz(item18, item16="EHAM0100")
    assert (model.departure.lat, model.departure.lon) == (53.5, 3.0)
    assert model.departure.name == name


def test_item18_dep_name_and_coordinate_with_destination_from_navdata(testdata):
    model = _zzzz("DEP/NORDERNEY 5330N00300E DEST/ZZZZ DOF/261215", nav(testdata, "test_fictitious_navdata.json"))
    assert model.departure.name == "NORDERNEY"
    assert (model.departure.lat, model.departure.lon) == (53.5, 3.0)
    assert model.points[0].name == "ZZZZ"
    assert any("Destination aerodrome ZZZZ: no coordinates" in w for w in model.warnings)
    assert not model.points[-1].resolved


def test_item18_dep_bearing_distance_from_significant_point(testdata):
    navdata = nav(testdata, "test_fictitious_navdata.json")
    model = _zzzz("DEP/ZZBBB090030 DEST/5600N00300E DOF/261215", navdata)
    assert model.departure.lat == pytest.approx(54.49695, abs=0.01)
    assert model.departure.lon == pytest.approx(3.8604, abs=0.01)
    assert any("magnetic variation ignored" in w for w in model.warnings)


@pytest.mark.parametrize("value", ["DEP/SOMEWHERE NORTH", "DEP/9999N00300E", "DEP/ZZQQQ090030"])
def test_item18_unparseable_dep_gives_warning_not_crash(value, testdata):
    model = _zzzz(value + " DEST/5600N00300E DOF/261215", nav(testdata, "test_fictitious_navdata.json"))
    assert model.departure.lat is None and not model.points[0].resolved
    assert any("Departure aerodrome ZZZZ: no coordinates" in w for w in model.warnings)


def test_item18_altn_coordinates_are_assigned_to_zzzz_alternates():
    model = _zzzz("DEST/5600N00300E DEP/5330N00300E ALTN/FIELD ONE 5500N00400E DOF/261215", item16="ZZZZ0100 ZZZZ")
    assert model.destination.alternates_info == [
        {"aerodrome": "ZZZZ", "name": "FIELD ONE", "lat": 55.0, "lon": 4.0},
    ]


def test_parse_item18_keywords():
    warnings = []
    fields = parse_item18("PBN/A1B1 DOF/261215 REG/PHABC RMK/DEP/ABC TEST", warnings)
    assert fields == {"PBN": "A1B1", "DOF": "261215", "REG": "PHABC", "RMK": "DEP/ABC TEST"}
    assert parse_item18("0", warnings) == {}
    assert warnings == []


# ---------------------------------------------------------------- tokenizer / resolver details

@pytest.mark.parametrize("text,speed,level", [
    ("N0395F320", "N0395", "F320"),
    ("K0750S1000", "K0750", "S1000"),
    ("M082F350", "M082", "F350"),
    ("N0100A045", "N0100", "A045"),
    ("N0120VFR", "N0120", "VFR"),
])
def test_speed_level_groups(text, speed, level):
    parsed = parse_speed_level(text)
    assert (parsed["speed_raw"], parsed["level_raw"]) == (speed, level)


@pytest.mark.parametrize("text", ["N395F320", "X0395F320", "N0395F32", "GIVMI", ""])
def test_invalid_speed_level_groups(text):
    assert parse_speed_level(text) is None


def test_coordinates_validation():
    assert parse_coordinate("5230N00510E") == pytest.approx((52.5, 5.1666667))
    assert parse_coordinate("52S005W") == (-52.0, -5.0)
    assert parse_coordinate("GIVMI") is None
    with pytest.raises(ValueError):
        parse_coordinate("9100N00000E")
    with pytest.raises(ValueError):
        parse_coordinate("5260N00000E")


def test_token_kinds():
    route = tokenize_route(
        "N0395F320 GIVMI1N GIVMI/N0400F340 Y101 5230N00510E BAM090025 DCT VFR C/ABC/M082F350/PLUS T",
        known_airways=frozenset({"Y101"}),
    )
    assert [(t.kind, t.text) for t in route.tokens] == [
        ("procedure", "GIVMI1N"), ("point", "GIVMI"), ("airway", "Y101"), ("coordinate", "5230N00510E"),
        ("bearing_distance", "BAM090025"), ("dct", "DCT"), ("rules", "VFR"),
        ("cruise_climb", "C/ABC/M082F350/PLUS"), ("truncation", "T"),
    ]
    assert route.tokens[1].change["speed_raw"] == "N0400"
    assert route.warnings == []


def test_unrecognised_tokens_warn_but_do_not_crash():
    broken = parse_fpl2012(
        "(FPL-TST1-IS\n-A320/M-S/S\n-EHAM0900\n-N0420F300 DCT 5200N00430E ?? 9999N00000E DCT 5100N00400E\n-LFPG0036\n-DOF/261215)"
    )
    assert any("'??'" in w for w in broken.warnings)
    assert any("out of range" in w for w in broken.warnings)
    assert [p.name for p in broken.points if p.kind == "coordinate"] == ["5200N00430E", "5100N00400E"]


def test_airway_with_point_not_on_it_draws_dct(testdata):
    navdata = nav(testdata, "test_fictitious_navdata.json")
    unknown = parse_fpl2012(
        "(FPL-TST1-IS\n-A320/M-S/S\n-ZZZZ1200\n-N0400F250 ZZAAA Y123 ZZCCC\n-ZZZZ0100\n"
        "-DEP/5330N00300E DEST/5600N00300E DOF/261215)",
        navdata,
    )
    assert any("Y123" in w for w in unknown.warnings)
    assert unknown.points[1].segment_to_next == {"type": "DCT"}
    off_airway = parse_fpl2012(
        "(FPL-TST1-IS\n-A320/M-S/S\n-ZZZZ1200\n-N0400F250 ZZAAA Y999 ZZDUP\n-ZZZZ0100\n"
        "-DEP/5330N00300E DEST/5600N00300E DOF/261215)",
        navdata,
    )
    assert any("ZZDUP is not on airway Y999" in w for w in off_airway.warnings)
    assert airway_expanded(off_airway) == {}
