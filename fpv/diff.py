"""Comparison of normalized flight models; mapping rows come from mapping.py."""
from dataclasses import asdict, is_dataclass
from datetime import datetime
from math import isclose
from typing import Any

from . import mapping
from .decode import ITEM18_NAMES, build_decoded
from .geo import distance_m
from .model import FlightModel, RoutePoint, point_label
from .timing import flight_timing

_PROFILE_PROPERTIES = frozenset({"TOP_OF_CLIMB", "TOP_OF_DESCENT"})


def _present(value: Any) -> bool:
    return value is not None and value != "" and value != [] and value != {}


def _status(a: Any, b: Any) -> str:
    if not _present(a) and not _present(b):
        return "absent"
    if not _present(a):
        return "only in B"
    if not _present(b):
        return "only in A"
    return "same" if _equal(a, b) else "different"


def _equal(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, (float, int)) or isinstance(b, float) and isinstance(a, (float, int)):
        return isclose(a, b, rel_tol=1e-6, abs_tol=0.01)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_equal(a[key], b[key]) for key in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_equal(x, y) for x, y in zip(a, b))
    return a == b


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    if is_dataclass(value) and not isinstance(value, type):
        return _json_value(asdict(value))
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def _get_path(model: FlightModel, path: str) -> Any:
    value: Any = model
    for part in path.split("."):
        if isinstance(value, list):
            value = [getattr(item, part, None) if not isinstance(item, dict) else item.get(part) for item in value]
            value = [item for item in value if _present(item)]
        elif isinstance(value, dict):
            value = value.get(part)
        else:
            value = getattr(value, part, None)
    return value


def _properties(point: RoutePoint) -> set[str]:
    return set(point.properties + point.estimated_properties) & _PROFILE_PROPERTIES


def _eligible(point: RoutePoint) -> bool:
    return point.source != "estimated" or bool(_properties(point))


def _matches(a: RoutePoint, b: RoutePoint) -> bool:
    if a.role != b.role:
        return False
    if a.name and b.name and a.kind != "coordinate" and b.kind != "coordinate":
        return a.name == b.name
    props_a, props_b = _properties(a), _properties(b)
    if props_a or props_b:
        return bool(props_a & props_b)
    # Coordinate tokens may correspond to unnamed FIXM trajectory elements.
    if (a.kind == "coordinate" or b.kind == "coordinate" or not a.name and not b.name) \
            and None not in (a.lat, a.lon, b.lat, b.lon):
        return distance_m(a.lat, a.lon, b.lat, b.lon) <= 10
    return False


def _point_data(point: RoutePoint | None) -> dict[str, Any] | None:
    if point is None:
        return None
    label = point_label(point)
    if label == "(unnamed)" and point.lat is not None and point.lon is not None:
        label = f"{point.lat:.5f}, {point.lon:.5f}"
    return {"label": label, "role": point.role, "filed": point.filed,
            "alt_m": point.alt_m, "alt_is_estimated": point.alt_is_estimated,
            "time_utc": _json_value(point.time_utc), "time_is_estimated": point.time_is_estimated,
            "change": _json_value(point.change)}


def compare_points(a: FlightModel, b: FlightModel) -> list[dict[str, Any]]:
    left = [p for p in a.points if _eligible(p)]
    right = [p for p in b.points if _eligible(p)]
    used: set[int] = set()
    result = []
    for point in left:
        index = next((i for i, other in enumerate(right) if i not in used and _matches(point, other)), None)
        other = right[index] if index is not None else None
        if index is not None:
            used.add(index)
        result.append(_point_row(point, other))
    result.extend(_point_row(None, point) for i, point in enumerate(right) if i not in used)
    return result


def _point_row(a: RoutePoint | None, b: RoutePoint | None) -> dict[str, Any]:
    def normalized_change(point: RoutePoint | None) -> dict:
        return {key: value for key, value in (point.change or {}).items() if key not in {"speed_raw", "level_raw"}} if point else {}

    return {
        "a": _point_data(a), "b": _point_data(b),
        "status": "both" if a and b else "only in A" if a else "only in B",
        "change_status": _status(normalized_change(a), normalized_change(b)),
        "altitude_delta_m": b.alt_m - a.alt_m if a and b and a.alt_m is not None and b.alt_m is not None else None,
        "time_delta_s": (b.time_utc - a.time_utc).total_seconds() if a and b and a.time_utc and b.time_utc else None,
    }


def _raw_rows(model: FlightModel) -> dict[tuple[str, str, str], tuple[list[str], int]]:
    result = {}
    for group in build_decoded(model):
        for row in group["rows"]:
            result[(group["id"], row["item"], row["label"])] = ([line["text"] for line in row["raw"]], row["raw_more"])
    return result


def _mapped_value(model: FlightModel, row: mapping.FieldMapping) -> dict[str, Any]:
    if row.item == "9a" and model.source_format == "FPL2012" and model.aircraft.count is None:
        return {"aircraft.count": 1}
    if row.item == "DOF":
        return {"date": model.departure.eobt.date().isoformat()} if model.departure.eobt else {}
    if row.item == "DEP" and model.departure.aerodrome not in {"ZZZZ", "AFIL"}:
        return {}
    if row.item == "DEST" and model.destination.aerodrome != "ZZZZ":
        return {}
    if row.item == "ALTN":
        entries = [info for info in model.destination.alternates_info if info.get("aerodrome") == "ZZZZ"]
        return {"destination.alternates_info": entries} if entries else {}
    if row.item in {"15c1", "15c2", "15c7"} or (row.item == "15c5" and row.content == "DCT"):
        kind = {"15c1": "SID", "15c2": "AIRWAY", "15c7": "STAR", "15c5": "DCT"}[row.item]
        segments = [kind if kind == "DCT" else p.segment_to_next.get("designator") or kind for p in model.points
                    if p.segment_to_next.get("type") == kind]
        return {"segments": list(dict.fromkeys(segments))} if segments else {}
    values = {path: _get_path(model, path) for path in row.model_fields}
    return {key: value for key, value in values.items() if _present(value)}


def compare_fields(a: FlightModel, b: FlightModel) -> list[dict[str, Any]]:
    raw_a, raw_b = _raw_rows(a), _raw_rows(b)
    fields = []
    for row in mapping.FIELD_MAPPINGS:
        label = row.content or row.item
        if "points" in row.model_fields:
            # Route structure and individual point values are compared in the separate point table.
            continue
        if row.model_fields:
            va = _mapped_value(a, row)
            vb = _mapped_value(b, row)
            basis = "normalized"
        else:
            key = (row.section, row.item, row.content or ITEM18_NAMES.get(row.item, row.item))
            va, more_a = raw_a.get(key, ([], 0))
            vb, more_b = raw_b.get(key, ([], 0))
            basis = "raw"
        status = "not comparable (truncated)" if basis == "raw" and (more_a or more_b) else _status(va, vb)
        if status != "absent":
            fields.append({"item": row.item, "label": label, "a": _json_value(va), "b": _json_value(vb),
                           "status": status, "basis": basis, "fixm_path": row.fixm})
    for label, paths in mapping.FIXM_ONLY[:3]:
        va = {path: _get_path(a, path) for path in paths} if a.source_format == "FIXM" else {}
        vb = {path: _get_path(b, path) for path in paths} if b.source_format == "FIXM" else {}
        va = {key: value for key, value in va.items() if _present(value)}
        vb = {key: value for key, value in vb.items() if _present(value)}
        status = _status(va, vb)
        if status != "absent":
            fields.append({"item": "", "label": label, "a": _json_value(va), "b": _json_value(vb),
                           "status": status, "basis": "FIXM-only", "fixm_path": ""})
    return fields


def _metrics(model: FlightModel) -> dict[str, Any]:
    points = [p for p in model.points if p.role != "alternate"]
    if model.truncated and points and points[-1].role == "destination":
        points = points[:-1]
    complete = len(points) >= 2 and all(p.lat is not None and p.lon is not None for p in points)
    distance = sum(distance_m(a.lat, a.lon, b.lat, b.lon) for a, b in zip(points, points[1:])) if complete else None
    altitudes = [point.alt_m for point in points if point.alt_m is not None]
    return {"point_count": len(points), "max_altitude_m": max(altitudes) if altitudes else None,
            "distance_m": distance, **flight_timing(model)}


def compare(a: FlightModel, b: FlightModel) -> dict[str, Any]:
    points = compare_points(a, b)
    return {"fields": compare_fields(a, b), "points": points, "metrics": {"a": _metrics(a), "b": _metrics(b)}}
