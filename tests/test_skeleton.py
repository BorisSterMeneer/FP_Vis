from io import BytesIO

from app import app
from fpv.model import FlightModel
from fpv.navdata import Navdata


def test_app_serves_empty_page():
    app.config["TESTING"] = True
    with app.test_client() as client:
        response = client.get("/")
        assert response.status_code == 200
        assert b"NOT FOR OPERATIONAL USE" in response.data


def test_parse_endpoint_reports_incomplete_fpl_as_400():
    app.config["TESTING"] = True
    with app.test_client() as client:
        response = client.post("/api/parse", data={
            "slot": "A",
            "file": (BytesIO(b"(FPL-UFO001-IS)"), "test.fpl"),
        }, content_type="multipart/form-data")
        assert response.status_code == 400
        assert "Item 9" in response.get_json()["error"]


def test_parse_api_accepts_fpl2012_with_test_navdata_flag():
    app.config["TESTING"] = True
    with open("testdata/fpl2012/EDDM-EDDL_UFO001.fpl", "rb") as source:
        with app.test_client() as client:
            response = client.post("/api/parse", data={
                "slot": "B",
                "file": (source, "EDDM-EDDL_UFO001.fpl"),
            }, content_type="multipart/form-data")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["format"] == "FPL2012"
    points = payload["model"]["points"]
    assert len(points) == 19                                  # 17 filed/expanded + estimated TOC and TOD
    assert len([p for p in points if p["source"] != "estimated"]) == 17
    assert payload["navdata"]["is_test"] is True


def test_test_navdata_banner_is_shown_only_for_the_fallback():
    app.config["TESTING"] = True
    with app.test_client() as client:
        html = client.get("/").get_data(as_text=True)
        assert "TEST navdata in use - not real data" in html
        assert 'id="testNavdataBanner" class="test-navdata-banner" role="alert" hidden' not in html
        app.config["NAVDATA"] = Navdata()  # real (non-test) navdata
        try:
            html = client.get("/").get_data(as_text=True)
        finally:
            app.config["NAVDATA"] = None
        assert 'role="alert" hidden>' in html


def test_canonical_model_defaults():
    model = FlightModel(source_format="FIXM")
    assert model.points == []
    assert model.warnings == []


def test_parse_api_accepts_fixm():
    app.config["TESTING"] = True
    with open("testdata/fixm/EDDM-EDDL_UFO001_FFP.xml", "rb") as source:
        with app.test_client() as client:
            response = client.post("/api/parse", data={
                "slot": "A",
                "file": (source, "EDDM-EDDL_UFO001_FFP.xml"),
            }, content_type="multipart/form-data")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["format"] == "FIXM"
    assert len(payload["model"]["points"]) == 22
