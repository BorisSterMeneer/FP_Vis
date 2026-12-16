from copy import deepcopy
from io import BytesIO
from pathlib import Path
from time import perf_counter

from lxml import etree
import pytest

from app import MAX_UPLOAD_BYTES, app


FIXTURES = Path(__file__).parent / "fixtures"
FIXM = "fixm/EDDM-EDDL_UFO001_FFP.xml"
EXTENDED = "fixm/EDDM-EDDL_UFO001_FFP_with_test_extension.xml"


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def post(client, data, **fields):
    return client.post("/api/parse", data={
        "slot": "A", "file": (BytesIO(data), "flight.xml"), **fields,
    }, content_type="multipart/form-data")


@pytest.mark.parametrize("filename", [
    "m01_missing_item16.fpl", "m02_not_a_flightplan.txt",
    "m03_truncated.xml", "m04_other_xml.xml",
])
def test_malformed_api_returns_readable_error(client, testdata, filename):
    response = post(client, (testdata / "malformed" / filename).read_bytes())
    assert response.status_code == 400
    assert len(response.get_json()["error"]) > 15
    assert response.get_json()["slot"] == "A"
    assert post(client, (testdata / FIXM).read_bytes()).status_code == 200


def test_hide_extensions_keeps_case_one_api_output(client, testdata):
    normal = post(client, (testdata / FIXM).read_bytes(), hide_extension_data="true").get_json()
    extended = post(client, (testdata / EXTENDED).read_bytes(), hide_extension_data="true").get_json()
    normal.pop("parse_time_ms")
    extended.pop("parse_time_ms")
    assert extended == normal
    visible = post(client, (testdata / EXTENDED).read_bytes()).get_json()
    assert len(visible["model"]["extensions"]) == 2
    assert sum(len(row.get("extensions", [])) for group in visible["panel"]["decoded"]
               for row in group["rows"]) == 2
    group = next(group for group in visible["panel"]["decoded"]
                 if any(row.get("extensions") for row in group["rows"]))
    assert group["id"] == "items7-16"
    assert next(row for row in group["rows"] if row.get("extensions"))["label"] == "Core: enRoute"


def test_nonstandard_leaf_is_visible(client, testdata):
    data = (testdata / FIXM).read_bytes().replace(
        b"<fx:enRoute/>",
        b'<fx:enRoute><x:odd xmlns:x="urn:example:odd">1</x:odd></fx:enRoute>',
    )
    result = post(client, data).get_json()
    assert result["model"]["extensions"][0]["leaves"] == [{"path": "odd", "value": "1"}]


def test_unknown_point_has_gap_and_warning(client, testdata):
    result = post(client, (testdata / "fpl2012/edge/e06_unknown_point.fpl").read_bytes()).get_json()
    assert any("ZZXXX" in warning for warning in result["model"]["warnings"])
    assert any("ZZXXX" in gap["names"] for gap in result["scene"]["gaps"])
    index = next(i for i, point in enumerate(result["model"]["points"]) if point["name"] == "ZZXXX")
    assert all(index not in run["point_indexes"] for run in result["scene"]["runs"])


@pytest.mark.parametrize("fixture", ["xxe.xml", "billion_laughs.xml"])
def test_xml_entities_are_never_resolved(client, tmp_path, monkeypatch, fixture):
    import fpv.parse_fixm as fixm

    secret = tmp_path / "secret.txt"
    secret.write_text("MUST_NOT_BE_READ", encoding="utf-8")
    data = (FIXTURES / fixture).read_bytes().replace(
        b"file:///nonexistent-fpv-secret.txt", secret.as_uri().encode()
    )
    original_parser = etree.XMLParser
    resolutions = []

    class NoResolver(etree.Resolver):
        def resolve(self, url, public_id, context):
            resolutions.append(url)
            raise AssertionError("An external entity must not be resolved")

    def parser(**kwargs):
        assert kwargs == {
            "resolve_entities": False, "no_network": True, "load_dtd": False, "huge_tree": False,
        }
        result = original_parser(**kwargs)
        result.resolvers.add(NoResolver())
        return result

    monkeypatch.setattr(fixm.etree, "XMLParser", parser)
    start = perf_counter()
    response = post(client, data)
    assert perf_counter() - start < 5
    assert response.status_code == 400
    assert b"MUST_NOT_BE_READ" not in response.data
    assert not resolutions


def test_upload_limit_for_parse_and_compare(client, testdata):
    oversized = b"x" * (MAX_UPLOAD_BYTES + 1)
    response = post(client, oversized)
    assert response.status_code == 413
    assert "5 MB" in response.get_json()["error"]
    response = client.post("/api/compare", data={
        "A": (BytesIO(oversized), "a.fpl"),
        "B": (BytesIO((testdata / FIXM).read_bytes()), "b.xml"),
    }, content_type="multipart/form-data")
    assert response.status_code == 413
    assert "5 MB" in response.get_json()["error"]


@pytest.fixture
def large_fixm(testdata):
    tree = etree.fromstring((testdata / FIXM).read_bytes())
    ns = {"fx": "http://www.fixm.aero/flight/4.3"}
    desired = tree.find(".//fx:routeTrajectoryGroup/fx:desired", ns)
    elements = desired.findall("fx:element", ns)
    for element in elements:
        desired.remove(element)
    for i in range(2000):
        desired.append(deepcopy(elements[i % len(elements)]))
    return etree.tostring(tree, encoding="utf-8", xml_declaration=True)


def test_2000_points_parse_and_produce_renderable_scene(client, large_fixm):
    start = perf_counter()
    response = post(client, large_fixm)
    elapsed = perf_counter() - start
    assert response.status_code == 200
    result = response.get_json()
    assert len(result["model"]["points"]) == len(result["scene"]["markers"]) == 2000
    assert sum(len(run["positions"]) for run in result["scene"]["runs"]) == 2000
    assert result["parse_time_ms"] > 0
    assert elapsed < 15, f"2,000-point API request took {elapsed:.2f} s"
    print(f"\n2,000 points: parse {result['parse_time_ms']:.2f} ms; API {elapsed:.2f} s")
