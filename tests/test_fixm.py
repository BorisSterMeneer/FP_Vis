from dataclasses import asdict
from datetime import datetime, timezone

import pytest

from fpv.detect import detect_format
from fpv.errors import FlightPlanParseError, NotFixmDocumentError
from fpv.model import point_label
from fpv.parse_fixm import parse_fixm


FIXM_PATH = "testdata/fixm/EDDM-EDDL_UFO001_FFP.xml"
EXTENSION_PATH = "testdata/fixm/EDDM-EDDL_UFO001_FFP_with_test_extension.xml"
FEET_PATH = "testdata/fixm/variants/f01_altitudes_in_feet.xml"
ABSOLUTE_PATH = "testdata/fixm/variants/f02_all_absolute_times.xml"
EHAM_PATH = "testdata/fixm/EHAM-LFPG_TST100_FFP.xml"
NM = 1852.0


@pytest.fixture
def model():
    return parse_fixm(FIXM_PATH)


def test_format_detection_for_fixm():
    data = open(FIXM_PATH, "rb").read()
    assert detect_format(data, "flight.xml") == "FIXM"


def test_fixm_core_identification_and_flight(model):
    assert model.source_format == "FIXM"
    assert model.identification.callsign == "UFO001"
    assert model.identification.registration == "AAAAAA"
    assert model.identification.aircraft_address == "000000"
    assert model.identification.gufi == "4322102a-a540-4604-baa0-564ff3002a3f"
    assert model.identification.iata_designator == "UFO1234"
    assert model.aircraft.type == "A319"
    assert model.aircraft.count == 1
    assert model.aircraft.wake_category == "M"
    assert model.aircraft.approach_category == "C"
    assert model.flight_rules == "I"
    assert model.flight_type == "S"


def test_fixm_route_has_22_points(model):
    assert len(model.points) == 22
    first = model.points[0]
    last = model.points[-1]
    assert (first.name, first.lat, first.lon) == (
        "EDDM", 48.35378333333333, 11.78608611111111
    )
    assert abs(first.alt_m - 441.0) < 0.001
    assert first.time_utc == datetime(2024, 6, 20, 0, 10, tzinfo=timezone.utc)
    assert (last.name, last.lat, last.lon) == (
        "EDDL", 51.280925, 6.757311111111111
    )


def test_fixm_top_of_climb_and_descent(model):
    toc = [point for point in model.points if "TOP_OF_CLIMB" in point.properties]
    tod = [point for point in model.points if "TOP_OF_DESCENT" in point.properties]
    assert len(toc) == 1
    assert len(tod) == 1
    assert toc[0].name is None
    assert tod[0].name is None
    assert abs(toc[0].alt_m - 9754.0) < 0.001
    assert abs(tod[0].alt_m - 9754.0) < 0.001
    assert toc[0].time_utc == datetime(2024, 6, 20, 0, 22, 40, tzinfo=timezone.utc)
    assert tod[0].time_utc == datetime(2024, 6, 20, 0, 39, 12, tzinfo=timezone.utc)


def test_fixm_route_metrics(model):
    assert max(point.alt_m for point in model.points) == pytest.approx(9754.0)
    assert model.points[-1].along_route_m == pytest.approx(556668.0)
    assert abs(model.cruise.speed_mps - 395 * 0.514444) < 0.001
    assert model.cruise.speed_raw == "395 KT"
    assert model.cruise.level_raw == "F320"
    assert model.cruise.level_m == pytest.approx(9753.6)
    assert model.total_eet_s == 53 * 60
    assert model.takeoff_mass_kg == pytest.approx(57157.0)


def _signature(model):
    return [
        (p.name, p.kind, p.lat, p.lon, p.alt_m, p.time_utc, p.along_route_m, p.properties, p.segment_to_next)
        for p in model.points
    ]


def test_f01_altitudes_in_feet_match_case_1(model, expected):
    assert expected["f01_altitudes_in_feet"]["file"].endswith("f01_altitudes_in_feet.xml")
    feet = parse_fixm(FEET_PATH)
    assert len(feet.points) == len(model.points) == 22
    for converted, reference in zip(feet.points, model.points):
        assert abs(converted.alt_m - reference.alt_m) <= 0.1
        assert (converted.name, converted.lat, converted.lon) == (reference.name, reference.lat, reference.lon)
        assert converted.time_utc == reference.time_utc
        assert converted.along_route_m == reference.along_route_m
        assert converted.properties == reference.properties
    assert feet.cruise == model.cruise
    assert feet.warnings == model.warnings


def test_f02_all_absolute_times_match_case_1(model, expected):
    assert expected["f02_all_absolute_times"]["file"].endswith("f02_all_absolute_times.xml")
    absolute = parse_fixm(ABSOLUTE_PATH)
    assert [p.time_utc for p in absolute.points] == [p.time_utc for p in model.points]
    assert absolute.points[-1].time_utc == datetime(2024, 6, 20, 1, 2, 26, tzinfo=timezone.utc)
    assert not any(p.time_is_estimated for p in absolute.points)
    assert _signature(absolute) == _signature(model)


def _case_1_text():
    with open(ABSOLUTE_PATH, encoding="utf-8") as source:
        return source.read()


def test_mixed_absolute_and_relative_times_in_one_file(model):
    text = _case_1_text()
    # point 8 (TOC, 00:22:40) as relative time instead of absolute
    absolute = "<fx:absoluteTime>2024-06-20T00:22:40Z</fx:absoluteTime>"
    assert text.count(absolute) == 1
    text = text.replace(
        absolute,
        "<fx:relativeTimeFromInitialPredictionPoint>P0Y0M0DT0H12M40S</fx:relativeTimeFromInitialPredictionPoint>",
    )
    mixed = parse_fixm(text.encode("utf-8"))
    assert [p.time_utc for p in mixed.points] == [p.time_utc for p in model.points]


def test_relative_first_point_without_anchor_gives_warning_not_wrong_time(model):
    text = _case_1_text()
    first = "<fx:absoluteTime>2024-06-20T00:10:00Z</fx:absoluteTime>"
    assert text.count(first) == 1
    text = text.replace(
        first,
        "<fx:relativeTimeFromInitialPredictionPoint>P0Y0M0DT0H0M0S</fx:relativeTimeFromInitialPredictionPoint>",
    )
    # the other points are absolute only, so no anchor can be derived for the first point
    parsed = parse_fixm(text.encode("utf-8"))
    assert parsed.points[0].time_utc is None
    assert parsed.points[0].time_is_estimated
    assert any("absolute time" in w for w in parsed.warnings)
    assert parsed.points[1].time_utc == model.points[1].time_utc


def test_eham_lfpg_ffp_points_and_distances(expected):
    case = expected["a01_EHAM_LFPG"]
    fixm = parse_fixm(EHAM_PATH)
    points = fixm.points
    assert len(points) == case["fixm_points"]
    unnamed = [p for p in points if p.name is None]
    assert len(unnamed) == case["fixm_unnamed_points"]
    assert all(p.kind == "trajectory_point" for p in unnamed)

    departure, destination = points[0], points[-1]
    for point, icao in ((departure, "EHAM"), (destination, "LFPG")):
        airport = case["airports"][icao]
        assert point.name == icao and point.kind == "airport"
        assert point.lat == pytest.approx(airport["lat"], abs=1e-6)
        assert point.lon == pytest.approx(airport["lon"], abs=1e-6)
        assert point.alt_m == pytest.approx(airport["elev_m"], abs=0.01)
    assert departure.alt_m < 0

    toc = [p for p in points if "TOP_OF_CLIMB" in p.properties]
    tod = [p for p in points if "TOP_OF_DESCENT" in p.properties]
    assert len(toc) == len(tod) == 1
    assert toc[0].along_route_m / NM == pytest.approx(case["fixm_toc_nm"], abs=0.05)
    assert tod[0].along_route_m / NM == pytest.approx(case["fixm_tod_nm"], abs=0.05)
    assert destination.along_route_m / NM == pytest.approx(case["total_distance_nm"], abs=0.05)
    assert all(p.time_utc is not None for p in points)
    assert fixm.identification.gufi and fixm.takeoff_mass_kg == pytest.approx(65000.0)


def test_fixm_roles_filed_and_labels(model, expected):
    assert [p.role for p in model.points] == ["departure"] + ["enroute"] * 20 + ["destination"]
    assert all(p.filed and p.via_airway is None for p in model.points)
    labels = [point_label(p) for p in model.points]
    assert labels[0] == "EDDM" and labels[-1] == "EDDL"
    assert labels.count("TOC") == labels.count("TOD") == 1

    eham = parse_fixm(EHAM_PATH)
    assert [p.role for p in eham.points] == ["departure"] + ["enroute"] * 6 + ["destination"]
    assert all(p.filed for p in eham.points)
    assert len([label for label in map(point_label, eham.points) if label == "(unnamed)"]) == 4
    assert set(expected["a01_EHAM_LFPG"]["airports"]) == {"EHAM", "LFPG"}


def test_raw_fields_are_keyed_by_indexed_path(model):
    fields = model.raw_fields
    prefix = "routeTrajectoryGroup/desired/element"
    altitudes = {k: v for k, v in fields.items() if k.endswith("/point4D/level/altitude")}
    assert len(altitudes) == 22
    assert fields[f"{prefix}[1]/point4D/level/altitude"] == {"value": "441.0", "uom": "M"}
    assert fields[f"{prefix}[5]/elementStartPoint/designatedPoint/designator"] == {"value": "ERNAS"}
    # no index where the element does not repeat among its siblings
    assert fields["aircraft/aircraftType/icaoAircraftTypeDesignator"] == {"value": "A319"}
    assert not any("extension" in key for key in fields)


def test_extension_content_is_not_in_raw_fields(model):
    assert parse_fixm(EXTENSION_PATH).raw_fields == model.raw_fields


def test_extension_file_core_identical_to_case_1(model):
    with_extension = parse_fixm(EXTENSION_PATH)
    assert len(with_extension.points) == 22
    core = asdict(with_extension)
    reference = asdict(model)
    extensions = core.pop("extensions")
    assert reference.pop("extensions") == []
    assert core == reference
    assert len(extensions) == 2


def test_extension_entries(model):
    extensions = parse_fixm(EXTENSION_PATH).extensions
    first, second = extensions
    assert first["path"] == second["path"] == "flight/enRoute"
    assert first["type"] == "{urn:example:test-extension-a:1.0}TestEnRouteExtensionType"
    assert first["namespace"] == "urn:example:test-extension-a:1.0"
    assert [(leaf["path"], leaf["value"]) for leaf in first["leaves"]] == [
        ("localSectorRemark", "TEST REMARK A"),
        ("entryPoint/designator", "LOHRE"),
        ("entryPoint/estimatedTime", "2024-06-20T00:33:00Z"),
    ]
    assert "TEST REMARK A" in first["xml_snippet"]
    assert second["type"] == "{urn:example:test-extension-b:1.0}OtherEnRouteExtensionType"
    assert second["namespace"] == "urn:example:test-extension-b:1.0"
    assert [(leaf["path"], leaf["value"]) for leaf in second["leaves"]] == [("flag", "true")]
    assert model.extensions == []


def test_non_standard_element_outside_extension_gets_warning():
    text = open(FIXM_PATH, encoding="utf-8").read()
    text = text.replace("<fx:enRoute/>", '<fx:enRoute><x:odd xmlns:x="urn:example:odd">1</x:odd></fx:enRoute>')
    parsed = parse_fixm(text.encode("utf-8"))
    assert [e["kind"] for e in parsed.extensions] == ["non_standard"]
    assert parsed.extensions[0]["namespace"] == "urn:example:odd"
    assert any("Non-standard element" in w for w in parsed.warnings)
    assert len(parsed.points) == 22


def test_m03_truncated_xml_gives_error_with_line_number(expected):
    path = "testdata/" + expected["m03_truncated"]["file"]
    with pytest.raises(FlightPlanParseError) as error:
        parse_fixm(path)
    assert error.value.line and error.value.line > 1
    assert "line" in str(error.value)


def test_m04_other_xml_is_not_a_fixm_document(expected):
    path = "testdata/" + expected["m04_other_xml"]["file"]
    with pytest.raises(NotFixmDocumentError, match="(?i)not a FIXM document"):
        parse_fixm(path)


@pytest.mark.parametrize("data", [b"", b"   ", b"plain text", b"<a><b></a>"])
def test_garbage_input_gives_typed_error(data):
    with pytest.raises(FlightPlanParseError):
        parse_fixm(data)
