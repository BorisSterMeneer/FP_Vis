"""ICAO FPL2012 Item 15: tokenizer and route resolver (navdata lookup, airway expansion)."""
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from .geo import FT_M, KT_MPS, NM_M, destination_point
from .model import RoutePoint
from .navdata import Navdata

_COORD_7 = re.compile(r"(\d{2})([NS])(\d{3})([EW])")
_COORD_11 = re.compile(r"(\d{2})(\d{2})([NS])(\d{3})(\d{2})([EW])")
_SPEED_LEVEL = re.compile(r"([NK]\d{4}|M\d{3})(F\d{3}|A\d{3}|S\d{4}|M\d{4}|VFR)")
_BEARING_DISTANCE = re.compile(r"([A-Z]{2,5})(\d{3})(\d{3})")
_PROCEDURE = re.compile(r"[A-Z]{2,5}\d[A-Z]")
_AIRWAY = re.compile(r"[A-Z]{1,2}\d{1,3}[A-Z]?")
_POINT = re.compile(r"[A-Z]{2,5}")

_NAVAID_TYPES = {"navaid", "vor", "dme", "vordme", "vortac", "ndb", "tacan"}


def parse_coordinate(text: str) -> Optional[tuple[float, float]]:
    """Parse 7-char (DDNDDDE) or 11-char (DDMMNDDDMME) coordinates.

    Returns None if text has another format, raises ValueError if the values are out of range.
    """
    m = _COORD_7.fullmatch(text)
    if m:
        lat_d, lat_m, hemi_ns, lon_d, lon_m, hemi_ew = m[1], 0, m[2], m[3], 0, m[4]
    else:
        m = _COORD_11.fullmatch(text)
        if not m:
            return None
        lat_d, lat_m, hemi_ns, lon_d, lon_m, hemi_ew = m[1], m[2], m[3], m[4], m[5], m[6]
    lat_d, lat_m, lon_d, lon_m = int(lat_d), int(lat_m), int(lon_d), int(lon_m)
    if lat_m >= 60 or lon_m >= 60 or lat_d > 90 or lon_d > 180 or (lat_d == 90 and lat_m) or (lon_d == 180 and lon_m):
        raise ValueError(f"coordinate {text} out of range")
    lat = lat_d + lat_m / 60.0
    lon = lon_d + lon_m / 60.0
    return (-lat if hemi_ns == "S" else lat), (-lon if hemi_ew == "W" else lon)


def parse_bearing_distance(text: str) -> Optional[tuple[str, int, int]]:
    m = _BEARING_DISTANCE.fullmatch(text)
    if not m:
        return None
    return m[1], int(m[2]), int(m[3])


def parse_speed_level(text: str) -> Optional[dict[str, Any]]:
    """Parse e.g. N0395F320, K0750S1000, M082F350, N0120VFR into a change/cruise dict."""
    m = _SPEED_LEVEL.fullmatch(text)
    if not m:
        return None
    speed, level = m[1], m[2]
    result: dict[str, Any] = {"speed_raw": speed, "level_raw": level}
    value = int(speed[1:])
    if speed[0] == "N":
        result["speed_mps"] = value * KT_MPS
    elif speed[0] == "K":
        result["speed_mps"] = value / 3.6
    else:
        result["speed_mach"] = value / 100.0
    if level != "VFR":
        digits = int(level[1:])
        result["level_m"] = digits * 100 * FT_M if level[0] in "FA" else digits * 10.0
    else:
        result["level_m"] = None
    return result


@dataclass
class Token:
    kind: str   # dct, rules, truncation, cruise_climb, coordinate, bearing_distance, airway, procedure, point, unknown
    text: str
    change: Optional[dict[str, Any]] = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Route:
    initial: Optional[dict[str, Any]]
    tokens: list[Token]
    warnings: list[str]


def tokenize_route(
    text: str, known_airways: set[str] | frozenset[str] = frozenset(), require_initial: bool = True
) -> Route:
    """require_initial=False: FIXM routeText (15c only), the cruising speed/level are separate elements."""
    warnings: list[str] = []
    words = text.upper().split()
    initial = None
    if words:
        initial = parse_speed_level(words[0])
        if initial is not None:
            words = words[1:]
        elif require_initial:
            warnings.append(f"Item 15 does not start with a speed/level group: '{words[0]}'.")
    tokens: list[Token] = []
    for word in words:
        if word == "DCT":
            tokens.append(Token("dct", word))
            continue
        if word in ("VFR", "IFR"):
            tokens.append(Token("rules", word, data={"rules": word}))
            continue
        if word == "T":
            tokens.append(Token("truncation", word))
            continue
        if word.startswith("C/"):
            tokens.append(Token("cruise_climb", word))
            continue
        base, _, suffix = word.partition("/")
        change = None
        if suffix:
            change = parse_speed_level(suffix)
            if change is None:
                warnings.append(f"Unrecognised speed/level change '{suffix}' in '{word}'.")
        try:
            coordinate = parse_coordinate(base)
        except ValueError:
            tokens.append(Token("unknown", word, data={"reason": "coordinate out of range"}))
            warnings.append(f"Coordinate '{base}' is out of range.")
            continue
        if coordinate is not None:
            tokens.append(Token("coordinate", base, change, {"lat": coordinate[0], "lon": coordinate[1]}))
            continue
        bd = parse_bearing_distance(base)
        if bd is not None:
            tokens.append(Token("bearing_distance", base, change, {"ref": bd[0], "bearing": bd[1], "distance_nm": bd[2]}))
        elif base in known_airways or (_AIRWAY.fullmatch(base) and not change):
            tokens.append(Token("airway", base))
        elif _PROCEDURE.fullmatch(base):
            tokens.append(Token("procedure", base))
        elif _POINT.fullmatch(base):
            tokens.append(Token("point", base, change))
        else:
            tokens.append(Token("unknown", word))
            warnings.append(f"Unrecognised Item 15 token '{word}'.")
    return Route(initial, tokens, warnings)


def _kind_for(nav_type: str) -> str:
    if nav_type == "airport":
        return "airport"
    return "navaid" if nav_type.lower() in _NAVAID_TYPES else "fix"


def resolve_route(
    route: Route,
    departure: RoutePoint,
    destination: RoutePoint,
    navdata: Navdata,
) -> tuple[list[RoutePoint], bool, list[str]]:
    """Build the point list. Returns (points, truncated, warnings).

    Unresolved points stay in the list (resolved=False, no coordinates) so the UI can draw a gap.
    """
    warnings: list[str] = []
    points: list[RoutePoint] = [departure]
    pending: dict[str, Any] = {"type": "DCT"}
    truncated = False
    tokens = route.tokens

    def reference() -> tuple[float, float] | None:
        for p in reversed(points):
            if p.lat is not None and p.lon is not None:
                return p.lat, p.lon
        return None

    def named_point(name: str) -> RoutePoint:
        entry = navdata.lookup(name, reference())
        if entry is None:
            warnings.append(f"Unknown point {name}: not in navdata, not drawn (gap).")
            return RoutePoint(name=name, kind="fix", resolved=False, source="file")
        return RoutePoint(
            name=name, kind=_kind_for(entry.type), lat=entry.lat, lon=entry.lon,
            resolved=True, source="navdata",
        )

    def append(point: RoutePoint, segment: dict[str, Any]) -> None:
        points[-1].segment_to_next = segment
        points.append(point)

    def build(token: Token) -> RoutePoint:
        if token.kind == "coordinate":
            point = RoutePoint(
                name=token.text, kind="coordinate", lat=token.data["lat"], lon=token.data["lon"],
                resolved=True, source="coordinate_in_route",
            )
        elif token.kind == "bearing_distance":
            ref = navdata.lookup(token.data["ref"], reference())
            if ref is None:
                warnings.append(
                    f"Bearing/distance {token.text}: reference point {token.data['ref']} not in navdata, not drawn (gap)."
                )
                point = RoutePoint(name=token.text, kind="coordinate", resolved=False, source="file")
            else:
                lat, lon = destination_point(
                    ref.lat, ref.lon, float(token.data["bearing"]), token.data["distance_nm"] * NM_M
                )
                warnings.append(
                    f"Bearing/distance {token.text}: magnetic variation ignored, bearing used as true."
                )
                point = RoutePoint(
                    name=token.text, kind="coordinate", lat=lat, lon=lon, resolved=True, source="navdata"
                )
        else:
            point = named_point(token.text)
        if token.change:
            point.change = dict(token.change)
        return point

    i = 0
    while i < len(tokens):
        token = tokens[i]
        kind = token.kind
        if kind == "dct":
            if pending["type"] != "SID":
                pending = {"type": "DCT"}
        elif kind == "procedure":
            if len(points) == 1:
                pending = {"type": "SID", "designator": token.text}
            elif all(t.kind in ("dct", "truncation") for t in tokens[i + 1:]):
                pending = {"type": "STAR", "designator": token.text}
            else:
                warnings.append(f"Procedure {token.text} in the middle of the route ignored.")
        elif kind in ("point", "coordinate", "bearing_distance"):
            append(build(token), pending)
            pending = {"type": "DCT"}
        elif kind == "airway":
            nxt = tokens[i + 1] if i + 1 < len(tokens) else None
            if nxt is None or nxt.kind != "point":
                warnings.append(f"Airway {token.text} is not followed by a point; ignored.")
            else:
                i += 1
                entry = points[-1]
                exit_point = build(nxt)
                names = navdata.airways.get(token.text)
                if names is None:
                    warnings.append(f"Airway {token.text} not in navdata; DCT drawn.")
                    append(exit_point, {"type": "DCT"})
                elif entry.name not in names or nxt.text not in names:
                    missing = entry.name if entry.name not in names else nxt.text
                    warnings.append(f"Point {missing} is not on airway {token.text}; DCT drawn.")
                    append(exit_point, {"type": "DCT"})
                else:
                    a, b = names.index(entry.name), names.index(nxt.text)
                    between = names[a + 1:b] if a < b else names[b + 1:a][::-1]
                    segment = {"type": "AIRWAY", "designator": token.text}
                    for name in between:
                        expanded = named_point(name)
                        expanded.filed = False
                        expanded.via_airway = token.text
                        append(expanded, segment)
                    append(exit_point, segment)
            pending = {"type": "DCT"}
        elif kind == "rules":
            points[-1].change = {**(points[-1].change or {}), "rules": token.data["rules"]}
        elif kind == "truncation":
            truncated = True
            break
        elif kind == "cruise_climb":
            warnings.append(f"Cruise climb '{token.text}' is not drawn.")
        i += 1

    if not truncated:
        append(destination, pending)
    return points, truncated, warnings


def derive_route_changes(points: list[RoutePoint]) -> list[dict[str, Any]]:
    return [
        {"at": point.name, "index": index, **point.change}
        for index, point in enumerate(points)
        if point.change
    ]
