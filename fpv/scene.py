"""Rendering data for the globe and the profile chart, computed on the server so it can be unit-tested.

Only facts are sent (coordinates, altitudes in metres, per-segment style); colours, sizes in pixels and the
vertical exaggeration are applied in the browser.

Segment styles:
  "dotted"  FPL2012 SID/STAR: procedure not resolved, the line is only a direct connection (drawn grey)
  "dashed"  altitude estimated (FPL2012 profile)
  "solid"   read from the file (FIXM trajectory)
Unresolved points are never bridged: they become a gap (no segment) and are listed in "gaps".

Marker kinds: "filed" (written in the flight plan), "airway" (added by airway expansion, drawn smaller),
"toc_tod" (TOP_OF_CLIMB / TOP_OF_DESCENT, read from FIXM or estimated), "estimated" (other estimated points).
"""
from typing import Any, Optional

from .geo import FT_M, NM_M, distance_m
from .model import FlightModel, RoutePoint, point_label

_TOC_TOD = {"TOP_OF_CLIMB": "TOC", "TOP_OF_DESCENT": "TOD"}


def _has_position(p: RoutePoint) -> bool:
    return p.resolved and p.lat is not None and p.lon is not None


def segment_style(model: FlightModel, a: RoutePoint, b: RoutePoint) -> str:
    if (model.source_format == "FPL2012" or model.route_from_text) and a.segment_to_next.get("type") in ("SID", "STAR"):
        return "dotted"
    if a.alt_is_estimated or b.alt_is_estimated:
        return "dashed"
    return "solid"


def marker_kind(p: RoutePoint) -> str:
    if any(name in _TOC_TOD for name in (*p.properties, *p.estimated_properties)):
        return "toc_tod"
    if p.filed:
        return "filed"
    return "airway" if p.via_airway else "estimated"


def _stations_nm(points: list[RoutePoint]) -> dict[int, float]:
    """Along-route distance (NM) per positioned point: as given in the file/estimate, else summed great circles."""
    positioned = [i for i, p in enumerate(points) if _has_position(p)]
    if positioned and all(points[i].along_route_m is not None for i in positioned):
        return {i: points[i].along_route_m / NM_M for i in positioned}
    result, total, previous = {}, 0.0, None
    for i in positioned:
        if previous is not None:
            q, p = points[previous], points[i]
            total += distance_m(q.lat, q.lon, p.lat, p.lon)
        result[i] = total / NM_M
        previous = i
    return result


def _fl(alt_m: Optional[float]) -> Optional[float]:
    return None if alt_m is None else round(alt_m / FT_M / 100, 2)


def build_scene(model: FlightModel) -> dict[str, Any]:
    points = model.points
    stations = _stations_nm(points)

    markers = [
        {
            "index": i, "label": point_label(p), "lat": p.lat, "lon": p.lon, "alt_m": p.alt_m,
            "alt_is_estimated": p.alt_is_estimated, "marker": marker_kind(p),
        }
        for i, p in enumerate(points) if _has_position(p)
    ]

    runs: list[dict[str, Any]] = []
    for i, (a, b) in enumerate(zip(points, points[1:])):
        if not (_has_position(a) and _has_position(b)):
            continue
        style = segment_style(model, a, b)
        if not runs or runs[-1]["style"] != style or runs[-1]["point_indexes"][-1] != i:
            runs.append({"style": style, "point_indexes": [i]})
        runs[-1]["point_indexes"].append(i + 1)
    for run in runs:
        idx = run["point_indexes"]
        run["positions"] = [[points[i].lon, points[i].lat, points[i].alt_m or 0.0] for i in idx]
        run["alt_known"] = [points[i].alt_m is not None for i in idx]

    gaps: list[dict[str, Any]] = []
    i = 0
    while i < len(points):
        if _has_position(points[i]):
            i += 1
            continue
        start = i
        while i < len(points) and not _has_position(points[i]):
            i += 1
        gaps.append({
            "names": [point_label(p) for p in points[start:i]],
            "from_index": start - 1 if start > 0 else None,
            "to_index": i if i < len(points) else None,
        })

    traces = [
        {
            "style": run["style"],
            "x_nm": [round(stations[i], 3) for i in run["point_indexes"]],
            "fl": [_fl(points[i].alt_m) for i in run["point_indexes"]],
            "text": [point_label(points[i]) for i in run["point_indexes"]],
        }
        for run in runs
    ]
    profile_markers = [
        {
            "index": i, "label": "/".join(_TOC_TOD[n] for n in (*p.properties, *p.estimated_properties) if n in _TOC_TOD),
            "x_nm": round(stations[i], 3), "fl": _fl(p.alt_m),
        }
        for i, p in enumerate(points)
        if i in stations and p.alt_m is not None and marker_kind(p) == "toc_tod"
    ]
    return {
        "markers": markers,
        "runs": runs,
        "gaps": gaps,
        "profile": {"traces": traces, "markers": profile_markers},
    }
