import pytest

from fpv.detect import detect_format
from fpv.errors import NotFixmDocumentError, UnknownFormatError


def _read(testdata, key, expected):
    return (testdata / expected[key]["file"]).read_bytes()


def test_m02_not_a_flightplan_is_unknown_format(testdata, expected):
    data = _read(testdata, "m02_not_a_flightplan", expected)
    with pytest.raises(UnknownFormatError, match="Unknown format"):
        detect_format(data, "m02_not_a_flightplan.txt")


def test_m04_other_xml_is_not_fixm(testdata, expected):
    data = _read(testdata, "m04_other_xml", expected)
    with pytest.raises(NotFixmDocumentError, match="Not a FIXM document"):
        detect_format(data, "m04_other_xml.xml")


def test_m03_truncated_xml_is_still_detected_as_fixm(testdata, expected):
    # the syntax error is reported by the parser (with line number), not by detection
    assert detect_format(_read(testdata, "m03_truncated", expected), "m03_truncated.xml") == "FIXM"


def test_fpl_files_are_detected(testdata):
    for name in ("fpl2012/EDDM-EDDL_UFO001.fpl", "fpl2012/EHAM-LFPG_TST100.fpl", "malformed/m01_missing_item16.fpl"):
        assert detect_format((testdata / name).read_bytes(), name) == "FPL2012"


@pytest.mark.parametrize("key,text", [
    ("m02_not_a_flightplan", "unknown format"),
    ("m03_truncated", "line"),
    ("m04_other_xml", "not a fixm document"),
])
def test_parse_api_reports_malformed_input_as_400(key, text, testdata, expected):
    from app import app

    app.config["TESTING"] = True
    path = testdata / expected[key]["file"]
    with app.test_client() as client:
        response = client.post("/api/parse", data={
            "slot": "A",
            "file": (path.open("rb"), path.name),
        }, content_type="multipart/form-data")
    assert response.status_code == 400
    assert text in response.get_json()["error"].lower()


@pytest.mark.parametrize("data", [b"", b"   \n", b"hello"])
def test_empty_or_garbage_is_unknown_format(data):
    with pytest.raises(UnknownFormatError):
        detect_format(data, "x.txt")
