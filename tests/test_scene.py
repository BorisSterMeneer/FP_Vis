"""Step 5: the JSON the API sends to the globe and the profile chart (rendering itself is checked in the browser)."""
from io import BytesIO

import pytest

from app import app
from fpv.geo import FT_M, NM_M

FIXM = "testdata/fixm/EDDM-EDDL_UFO001_FFP.xml"
FPL = "testdata/fpl2012/EDDM-EDDL_UFO001.fpl"


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def post(client, path, slot="A"):
    with open(path, "rb") as source:
        response = client.post("/api/parse", data={"slot": slot, "file": (BytesIO(source.read()), "x")},
                               content_type="multipart/form-data")
    assert response.status_code == 200
    return response.get_json()


@pytest.fixture
def fixm(client):
    return post(client, FIXM)


@pytest.fixture
def fpl(client):
    return post(client, FPL, "B")


# ---------------------------------------------------------------- a. one FIXM flight

def test_fixm_is_one_solid_run_with_all_trajectory_points(fixm):
    points, scene = fixm["model"]["points"], fixm["scene"]
    (run,) = scene["runs"]
    assert run["style"] == "solid" and run["point_indexes"] == list(range(22))
    assert scene["gaps"] == []
    # [lon, lat, altitude in metres]; the browser multiplies the altitude by the exaggeration
    assert run["positions"][0] == [pytest.approx(11.78609), pytest.approx(48.35378), pytest.approx(441.0)]
    assert run["positions"][-1][2] == pytest.approx(41.0)
    assert max(position[2] for position in run["positions"]) == pytest.approx(9754.0, abs=1.0)
    assert run["positions"] == [[p["lon"], p["lat"], p["alt_m"]] for p in points]
    assert all(run["alt_known"])


def test_fixm_markers_and_labels(fixm):
    markers = fixm["scene"]["markers"]
    assert [m["label"] for m in markers][:4] == ["EDDM", "DM060", "DM063", "GIVMI"]
    assert len(markers) == 22
    assert {m["label"]: m["marker"] for m in markers if m["marker"] != "filed"} == {"TOC": "toc_tod", "TOD": "toc_tod"}
    assert not any(m["alt_is_estimated"] for m in markers)
    assert [m["index"] for m in markers] == list(range(22))      # index into model.points for the click popup


# ---------------------------------------------------------------- b. overlay: styles per segment

def test_fpl_styles_dotted_sid_star_dashed_estimated(fpl):
    runs, points = fpl["scene"]["runs"], fpl["model"]["points"]
    assert [(r["style"], r["point_indexes"][0], r["point_indexes"][-1]) for r in runs] == [
        ("dotted", 0, 1),      # SID EDDM -> GIVMI, procedure not resolved
        ("dashed", 1, 17),     # estimated altitudes, GIVMI .. DOMUX
        ("dotted", 17, 18),    # STAR DOMUX -> EDDL
    ]
    assert [points[i]["name"] for i in (0, 1, 17, 18)] == ["EDDM", "GIVMI", "DOMUX", "EDDL"]
    for run in runs:
        assert run["positions"] == [[points[i]["lon"], points[i]["lat"], points[i]["alt_m"]]
                                    for i in run["point_indexes"]]
    assert points[0]["alt_m"] == pytest.approx(441.0) and points[-1]["alt_m"] == pytest.approx(41.0)


def test_fpl_marker_kinds_airway_points_are_smaller_class(fpl):
    kinds = {m["label"]: m["marker"] for m in fpl["scene"]["markers"]}
    assert [name for name, kind in kinds.items() if kind == "airway"] == [
        "ERNAS", "TALAL", "ERMEL", "TEKTU", "SOGMI", "ARPEG", "BADGO", "ABILU", "INBAX"]
    assert kinds["TOC"] == kinds["TOD"] == "toc_tod"
    assert kinds["GIVMI"] == kinds["INBED"] == kinds["EDDM"] == kinds["EDDL"] == "filed"


def test_unresolved_point_is_a_gap_not_a_segment(client, testdata):
    data = post(client, str(testdata / "fpl2012/edge/e06_unknown_point.fpl"))
    scene, points = data["scene"], data["model"]["points"]
    names = [p["name"] for p in points]
    gap_index = names.index("ZZXXX")
    assert scene["gaps"] == [{"names": ["ZZXXX"], "from_index": gap_index - 1, "to_index": gap_index + 1}]
    assert [r["point_indexes"] for r in scene["runs"]] == [[0, 1], [3, 4]]      # nothing bridges the gap
    assert gap_index not in [m["index"] for m in scene["markers"]]
    assert all(None not in position for run in scene["runs"] for position in run["positions"])


# ---------------------------------------------------------------- c. profile chart

def test_profile_traces_use_fl_and_nm(fixm, fpl):
    for data, style in ((fixm, "solid"), (fpl, "dashed")):
        points, profile = data["model"]["points"], data["scene"]["profile"]
        trace = next(t for t in profile["traces"] if t["style"] == style)
        assert max(trace["fl"]) == pytest.approx(320.0, abs=0.1)
        assert trace["x_nm"] == sorted(trace["x_nm"])
        assert len(trace["x_nm"]) == len(trace["fl"]) == len(trace["text"])
        assert [m["label"] for m in profile["markers"]] == ["TOC", "TOD"]
        assert [m["fl"] for m in profile["markers"]] == [pytest.approx(320.0, abs=0.1)] * 2
        total = points[-1]["along_route_m"] / NM_M
        assert profile["markers"][0]["x_nm"] < profile["markers"][1]["x_nm"] < total


def test_profile_x_is_along_route_distance_in_nm(fixm):
    points, trace = fixm["model"]["points"], fixm["scene"]["profile"]["traces"][0]
    assert trace["x_nm"][-1] == pytest.approx(points[-1]["along_route_m"] / NM_M, abs=0.001)
    assert trace["fl"][0] == pytest.approx(441.0 / FT_M / 100, abs=0.01)


def test_profile_traces_break_at_a_gap_and_have_no_altitude_for_unknown(client, testdata):
    data = post(client, str(testdata / "fpl2012/edge/e06_unknown_point.fpl"))
    traces = data["scene"]["profile"]["traces"]
    assert len(traces) == 2 and all(None not in t["fl"] for t in traces)


# ---------------------------------------------------------------- config / banner

def test_config_endpoint_without_and_with_ion_token(client, tmp_path, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, "BASE_DIR", tmp_path)
    assert client.get("/api/config").get_json() == {"cesium_ion_token": None}
    (tmp_path / "config.json").write_text('{"cesium_ion_token": "  abc  "}', encoding="utf-8")
    assert client.get("/api/config").get_json() == {"cesium_ion_token": "abc"}
    (tmp_path / "config.json").write_text("not json", encoding="utf-8")
    assert client.get("/api/config").get_json() == {"cesium_ion_token": None}
    (tmp_path / "config.json").write_text('{"cesium_ion_token": 5}', encoding="utf-8")
    assert client.get("/api/config").get_json() == {"cesium_ion_token": None}


def test_response_flags_test_navdata_for_the_banner(fpl):
    assert fpl["navdata"]["is_test"] is True
