from pathlib import Path
import json
import time
import webbrowser
from dataclasses import asdict

from flask import Flask, jsonify, render_template, request
from lxml import etree
from werkzeug.exceptions import RequestEntityTooLarge

from fpv.decode import build_panel
from fpv.detect import detect_format
from fpv.diff import compare
from fpv.errors import FlightPlanParseError, NavdataError
from fpv.model import point_label
from fpv.navdata import Navdata, default_navdata
from fpv.parse_fixm import parse_fixm
from fpv.parse_fpl2012 import parse_fpl2012
from fpv.profile import ProfileConfig, estimate_profile
from fpv.scene import build_scene
from fpv.timing import flight_timing


BASE_DIR = Path(__file__).resolve().parent
app = Flask(__name__, static_folder="static", template_folder="templates")
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
app.config["MAX_CONTENT_LENGTH"] = 2 * MAX_UPLOAD_BYTES + 64 * 1024
_navdata_cache: tuple[tuple, Navdata] | None = None


@app.errorhandler(RequestEntityTooLarge)
def upload_too_large(_error):
    return jsonify({"error": "Upload too large. Each flight plan must be at most 5 MB."}), 413


def read_upload(file):
    data = file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise RequestEntityTooLarge()
    return data


def get_navdata() -> Navdata:
    """Navdata from data/navdata/ (testdata fallback only if empty); reloaded when files change."""
    global _navdata_cache
    if app.config.get("NAVDATA") is not None:
        return app.config["NAVDATA"]
    files = [
        path for folder in ("data/navdata", "testdata/navdata")
        for pattern in ("*.json", "*.csv")
        for path in sorted((BASE_DIR / folder).glob(pattern))
    ]
    signature = tuple((str(p), p.stat().st_mtime_ns) for p in files)
    if _navdata_cache is None or _navdata_cache[0] != signature:
        _navdata_cache = (signature, default_navdata(BASE_DIR))
    return _navdata_cache[1]


def model_to_dict(model):
    data = asdict(model)
    for source, converted in zip(model.points, data["points"]):
        converted["label"] = point_label(source)

    def convert(value):
        if hasattr(value, "isoformat"):
            return value.isoformat().replace("+00:00", "Z")
        if isinstance(value, dict):
            return {key: convert(item) for key, item in value.items()}
        if isinstance(value, list):
            return [convert(item) for item in value]
        return value

    return convert(data)


def navdata_info() -> dict:
    try:
        navdata = get_navdata()
    except NavdataError as exc:
        return {"is_test": False, "sources": [], "error": str(exc)}
    return {"is_test": navdata.is_test, "sources": navdata.sources}


def parse_model(data: bytes, filename: str, config: ProfileConfig):
    source_format = detect_format(data, filename)
    if source_format == "FIXM":
        return parse_fixm(data, get_navdata)
    return estimate_profile(parse_fpl2012(data, get_navdata()), config)


@app.get("/")
def index():
    return render_template("index.html", test_navdata=navdata_info()["is_test"])


@app.post("/api/parse")
def parse_flight_plan():
    file = request.files.get("file")
    slot = request.form.get("slot", "A")
    if file is None:
        return jsonify({"error": "No flight plan file was uploaded."}), 400
    if slot not in {"A", "B"}:
        return jsonify({"error": "Slot must be A or B."}), 400

    filename = file.filename or "flight-plan"
    data = read_upload(file)
    try:
        config = ProfileConfig(
            climb_ft_per_nm=float(request.form.get("climb_ft_per_nm", 400)),
            descent_ft_per_nm=float(request.form.get("descent_ft_per_nm", 318)),
            taxi_s=int(round(float(request.form.get("taxi_min", 10)) * 60)),
        )
    except (ValueError, OverflowError) as exc:
        return jsonify({"slot": slot, "filename": filename, "error": f"Invalid profile settings: {exc}"}), 400
    try:
        start = time.perf_counter()
        model = parse_model(data, filename, config)
        parse_time_ms = (time.perf_counter() - start) * 1000
    except NavdataError as exc:
        return jsonify({"slot": slot, "filename": filename, "error": f"Navdata problem: {exc}"}), 500
    except (FlightPlanParseError, ValueError, etree.XMLSyntaxError) as exc:
        return jsonify({"slot": slot, "filename": filename, "error": str(exc)}), 400
    if request.form.get("hide_extension_data") == "true":
        model.extensions = []
    return jsonify({
        "slot": slot,
        "filename": filename,
        "format": model.source_format,
        "parse_time_ms": round(parse_time_ms, 2),
        "model": model_to_dict(model),
        "timing": flight_timing(model),
        "scene": build_scene(model),
        "panel": build_panel(model),
        "navdata": navdata_info(),
    })


@app.post("/api/compare")
def compare_flight_plans():
    files = [request.files.get("A"), request.files.get("B")]
    if any(file is None for file in files):
        return jsonify({"error": "Both flight plan files are required."}), 400
    try:
        models = [parse_model(read_upload(file), file.filename or "flight-plan", ProfileConfig()) for file in files]
    except NavdataError as exc:
        return jsonify({"error": f"Navdata problem: {exc}"}), 500
    except (FlightPlanParseError, ValueError, etree.XMLSyntaxError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(compare(models[0], models[1]))


def load_config() -> dict:
    """Optional config.json next to app.py; only the Cesium Ion token is used. Bad files are ignored."""
    try:
        data = json.loads((BASE_DIR / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


@app.get("/api/config")
def client_config():
    token = load_config().get("cesium_ion_token")
    return jsonify({"cesium_ion_token": token.strip() if isinstance(token, str) and token.strip() else None})


if __name__ == "__main__":
    if not app.config.get("TESTING"):
        webbrowser.open("http://127.0.0.1:5000/")
    app.run(host="127.0.0.1", port=5000, debug=False)
