from io import BytesIO
from pathlib import Path

import pytest

from app import app
from fpv.diff import compare
from fpv.model import FlightModel, RoutePoint
from fpv.navdata import Navdata
from fpv.parse_fixm import parse_fixm
from fpv.parse_fpl2012 import parse_fpl2012
from fpv.profile import estimate_profile


def models(testdata, fpl, fixm, profile=True):
    nav = Navdata()
    for name in ("mini_navdata.json", "test_airports.json"):
        nav.add_json_file(testdata / "navdata" / name)
    left = parse_fpl2012(testdata / fpl, nav)
    return (estimate_profile(left) if profile else left), parse_fixm(testdata / fixm, nav)


def test_case1_matches_expanded_route_and_fixm_only_points(testdata):
    fpl, fixm = models(testdata, "fpl2012/EDDM-EDDL_UFO001.fpl", "fixm/EDDM-EDDL_UFO001_FFP.xml", profile=False)
    result = compare(fpl, fixm)
    assert {row["b"]["label"] for row in result["points"] if row["status"] == "only in B"} == {
        "DM060", "DM063", "BAM", "TOC", "TOD"}
    assert not [row for row in result["points"] if row["status"] == "only in A"]
    assert next(row for row in result["fields"] if row["item"] == "10a")["status"] == "same"
    estimated = compare(estimate_profile(fpl), fixm)
    for name in ("TOC", "TOD"):
        row = next(r for r in estimated["points"] if r["b"] and r["b"]["label"] == name)
        assert row["status"] == "both" and not row["a"]["filed"]
        assert row["altitude_delta_m"] is not None and row["time_delta_s"] is not None
    reverse = compare(fixm, fpl)
    assert {row["a"]["label"] for row in reverse["points"] if row["status"] == "only in A"} == {
        "DM060", "DM063", "BAM", "TOC", "TOD"}


def test_a01_eham_lfpg_diff(testdata, expected):
    case = expected["a01_EHAM_LFPG"]
    fpl, fixm = models(testdata, case["fpl"], case["fixm"])
    result = compare(fpl, fixm)
    assert len(result["points"]) == 8
    assert all(row["status"] == "both" for row in result["points"])
    assert {r["label"] for r in result["fields"] if r["basis"] == "FIXM-only"} == {
        "GUFI", "IATA flight designator", "takeoffMass"}
    assert next(row for row in result["fields"] if row["item"] == "PBN")["status"] == "same"
    assert next(row for row in result["fields"] if row["item"] == "9a")["status"] == "same"
    assert next(row for row in result["fields"] if row["item"] == "15c5" and row["label"] == "DCT")["status"] == "same"
    assert not any(row["item"] in ("DEP", "DEST", "ALTN") for row in result["fields"])
    assert result["metrics"]["b"]["point_count"] == case["fixm_points"]
    assert result["metrics"]["b"]["distance_m"] / 1852 == pytest.approx(case["total_distance_nm"], abs=1)


def test_duplicate_names_roles_and_unmatched_points_are_not_collapsed():
    a = FlightModel("FPL2012", points=[
        RoutePoint(name="ZZZZ", role="departure"),
        RoutePoint(name="DUP"), RoutePoint(name="DUP"),
        RoutePoint(name="ZZZZ", role="destination"),
        RoutePoint(estimated_properties=["LEVEL_OFF"], source="estimated", filed=False),
    ])
    b = FlightModel("FIXM", points=[
        RoutePoint(name="ZZZZ", role="destination"), RoutePoint(name="DUP"),
        RoutePoint(name="ZZZZ", role="departure"),
    ])
    result = compare(a, b)
    assert [row["status"] for row in result["points"]].count("both") == 3
    assert [row["status"] for row in result["points"]].count("only in A") == 1
    assert result["metrics"]["a"]["distance_m"] is None


def test_route_changes_are_compared_at_the_matched_point(testdata):
    nav = Navdata().add_json_file(testdata / "navdata/test_fictitious_navdata.json")
    fpl = parse_fpl2012(testdata / "fpl2012/edge/e03_speed_level_change.fpl", nav)
    fixm = parse_fixm(Path(__file__).parent / "fixtures/e03_speed_level_change.xml")
    row = next(row for row in compare(fpl, fixm)["points"] if row["a"] and row["a"]["label"] == "ZZBBB")
    assert row["status"] == "both" and row["change_status"] == "same"
    fixm.points[2].change["level_m"] += 100
    row = next(row for row in compare(fpl, fixm)["points"] if row["a"] and row["a"]["label"] == "ZZBBB")
    assert row["change_status"] == "different"


def test_unnamed_fixm_coordinates_match_when_comparing_two_fixm_files(testdata):
    path = testdata / "fixm/EHAM-LFPG_TST100_FFP.xml"
    result = compare(parse_fixm(path), parse_fixm(path))
    assert len(result["points"]) == 8
    assert all(row["status"] == "both" for row in result["points"])


def test_compare_api_handles_both_slots_and_missing_file(testdata):
    app.config["TESTING"] = True
    with app.test_client() as client:
        assert client.post("/api/compare").status_code == 400
        with (testdata / "fpl2012/EHAM-LFPG_TST100.fpl").open("rb") as fpl, \
             (testdata / "fixm/EHAM-LFPG_TST100_FFP.xml").open("rb") as fixm:
            response = client.post("/api/compare", data={
                "A": (BytesIO(fpl.read()), "a.fpl"), "B": (BytesIO(fixm.read()), "b.xml"),
            })
        assert response.status_code == 200
        assert all(row["status"] == "both" for row in response.get_json()["points"])
        response = client.post("/api/compare", data={
            "A": (BytesIO(b"not a flight plan"), "bad.txt"),
            "B": (BytesIO(b"not a flight plan"), "bad.txt"),
        })
        assert response.status_code == 400 and response.get_json()["error"]
