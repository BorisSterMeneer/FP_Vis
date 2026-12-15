"""ICAO FPL2012 message parser (Items 7-19)."""
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .errors import FlightPlanParseError
from .geo import NM_M, destination_point
from .model import (
    Aircraft,
    Capabilities,
    Cruise,
    Departure,
    Destination,
    FlightModel,
    Identification,
    RoutePoint,
    sorted_codes,
)
from .navdata import Navdata
from .route import derive_route_changes, parse_bearing_distance, parse_coordinate, resolve_route, tokenize_route

# (item number, description, shape, required) in the fixed order of the message
ITEMS = (
    (7, "aircraft identification", r"[A-Z0-9]{2,7}(?:/[AC]\d{4})?", True),
    (8, "flight rules and type of flight", r"[IVYZ][SNGMX]", True),
    (9, "number, type of aircraft and wake turbulence category", r"\d{0,2}[A-Z][A-Z0-9]{1,3}/[LMHJ]", True),
    (10, "equipment and capabilities", r"[A-Z0-9]+/[A-Z0-9]+", True),
    (13, "departure aerodrome and time", r"[A-Z]{4}\d{4}", True),
    (15, "route", r"[NKM]\d{3,4}(?:[FASM]\d{3,4}|VFR)(?: .*)?", True),
    (16, "destination aerodrome, total EET and alternates", r"[A-Z]{4}\d{4}(?: [A-Z]{4}){0,2}", True),
    (18, "other information", r"0|[A-Z]{2,5}/.*", True),
    (19, "supplementary information", r"[A-Z]/.*", False),
)
_SHAPES = {number: re.compile(shape, re.DOTALL) for number, _, shape, _ in ITEMS}
_NAMES = {number: name for number, name, _, _ in ITEMS}

ITEM18_KEYS = (
    "STS", "PBN", "NAV", "COM", "DAT", "SUR", "DEP", "DEST", "DOF", "REG", "EET", "SEL", "TYP",
    "CODE", "DLE", "OPR", "ORGN", "PER", "ALTN", "RALT", "TALT", "RIF", "RMK",
)
_KEY_RE = re.compile(r"(?:(?<=\s)|^)(" + "|".join(sorted(ITEM18_KEYS, key=len, reverse=True)) + r")/")

_DATALINK = {f"J{n}" for n in range(1, 8)}
_COMM = {"E1", "E2", "E3", "H", "U", "V", "Y", "M1", "M2", "M3"} | {f"P{n}" for n in range(1, 10)}


def _decode(data: bytes | str | Path) -> str:
    if isinstance(data, Path):
        data = data.read_bytes()
    if isinstance(data, bytes):
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return data.decode("latin-1")
    if not data.lstrip().startswith("(") and len(data) < 260:
        try:
            path = Path(data)
            if path.is_file():
                return path.read_text(encoding="utf-8-sig")
        except (OSError, ValueError):
            pass
    return data


def split_items(text: str, warnings: list[str]) -> dict[int, str]:
    """Split the message into items, validating each against its expected shape in order."""
    text = text.strip()
    if not text.upper().startswith("(FPL"):
        raise FlightPlanParseError("Not an FPL message: it must start with '(FPL'.")
    if text.endswith(")"):
        text = text[:-1]
    else:
        warnings.append("FPL message is not closed with ')'.")
    body = text[4:]
    if not body.startswith("-"):
        raise FlightPlanParseError("Malformed FPL message: expected '-' after '(FPL'.")
    fields = [re.sub(r"\s+", " ", part).strip() for part in body[1:].split("-")]

    items: dict[int, str] = {}
    position = 0
    for number, name, _, required in ITEMS:
        if number >= 18:
            break
        field = fields[position] if position < len(fields) else None
        if field is not None and _SHAPES[number].fullmatch(field):
            items[number] = field
            position += 1
            continue
        if field is None:
            raise FlightPlanParseError(f"Item {number} ({name}) is missing: the message ends before it.")
        later = [n for n, _, _, _ in ITEMS if n > number and _SHAPES[n].fullmatch(field)]
        if later:
            raise FlightPlanParseError(
                f"Item {number} ({name}) is missing: field {position + 1} '{field}' looks like item {later[0]} "
                f"({_NAMES[later[0]]})."
            )
        raise FlightPlanParseError(f"Item {number} ({name}) is malformed: '{field}'.")

    rest = fields[position:]
    if not rest:
        raise FlightPlanParseError("Item 18 (other information) is missing: the message ends before it.")
    if not _SHAPES[18].fullmatch(rest[0]):
        raise FlightPlanParseError(f"Item 18 ({_NAMES[18]}) is malformed: '{rest[0]}'.")
    item18, item19 = rest[0], []
    for field in rest[1:]:
        # a '-' inside item 18 text (e.g. in RMK) is not an item boundary
        if item19 or _SHAPES[19].fullmatch(field):
            item19.append(field)
        else:
            item18 += "-" + field
    items[18] = item18
    if item19:
        items[19] = " ".join(item19)
    return items


def parse_item18(text: str, warnings: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    if text == "0":
        return result
    matches: list[re.Match] = []
    for match in _KEY_RE.finditer(text):
        matches.append(match)
        if match[1] == "RMK":  # everything after RMK/ is remark text
            break
    if not matches:
        warnings.append(f"Item 18 has no recognised keyword: '{text}'.")
        return result
    if text[:matches[0].start()].strip():
        warnings.append(f"Item 18: unrecognised text before first keyword: '{text[:matches[0].start()].strip()}'.")
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        key = match[1]
        if key in result:
            warnings.append(f"Item 18: keyword {key}/ occurs more than once; first value used.")
            continue
        result[key] = text[match.end():end].strip()
    return result


def _parse_locations(value: str, navdata: Navdata, warnings: list[str], label: str) -> list[dict[str, Any]]:
    """Split an Item 18 DEP/DEST/ALTN value into entries {name, lat, lon}.

    A coordinate or bearing/distance token closes an entry; the words before it are its name.
    """
    entries: list[dict[str, Any]] = []
    words: list[str] = []

    def close(lat=None, lon=None):
        entries.append({"name": " ".join(words) or None, "lat": lat, "lon": lon})
        words.clear()

    for word in value.upper().split():
        try:
            coordinate = parse_coordinate(word)
        except ValueError:
            warnings.append(f"Item 18 {label}/: coordinate '{word}' is out of range.")
            close()
            continue
        if coordinate is not None:
            close(*coordinate)
            continue
        bd = parse_bearing_distance(word)
        if bd is not None:
            ref = navdata.lookup(bd[0])
            if ref is None:
                warnings.append(f"Item 18 {label}/: reference point {bd[0]} of '{word}' not in navdata.")
                close()
            else:
                lat, lon = destination_point(ref.lat, ref.lon, float(bd[1]), bd[2] * NM_M)
                warnings.append(f"Item 18 {label}/ {word}: magnetic variation ignored, bearing used as true.")
                close(lat, lon)
            continue
        words.append(word)
    if words:
        close()
    return entries


def _split_codes(text: str) -> list[str]:
    return re.findall(r"[A-Z]\d?", text)


def _capabilities(item10: str, fields: dict[str, str]) -> Capabilities:
    part_a, _, part_b = item10.partition("/")
    codes = [] if part_a == "N" else _split_codes(part_a)
    comm, datalink, nav = [], [], []
    for code in codes:
        if code == "S":
            continue
        if code in _DATALINK:
            datalink.append(code)
        elif code in _COMM:
            comm.append(code)
        else:
            nav.append(code)

    def free_text(key: str) -> Optional[str]:
        return " ".join(fields[key].split()) or None if key in fields else None

    return Capabilities(
        comm=sorted_codes(comm),
        datalink=sorted_codes(datalink),
        nav=sorted_codes(nav),
        pbn=sorted_codes(re.findall(r"[A-Z]\d", fields.get("PBN", ""))),
        surveillance=sorted_codes([] if part_b == "N" else _split_codes(part_b)),
        standard="S" in codes,
        other_comm=free_text("COM"),
        other_datalink=free_text("DAT"),
        other_nav=free_text("NAV"),
        other_surveillance=free_text("SUR"),
        special_handling=fields["STS"].split() if "STS" in fields else [],
        selcal=free_text("SEL"),
    )


def _parse_eet(value: str, warnings: list[str]) -> list[dict[str, Any]]:
    """Item 18 EET/: space-separated location + HHMM entries, e.g. 'EDGG0012 EDDF0030 5230N00510E0045 20W0100'.

    location_type: 'region' (4 letters: FIR/UIR), 'point' (2/3/5 letters or a coordinate, given as 'lat lon'
    in decimal degrees) or 'longitude' (e.g. 20W, decimal degrees): the same structure as the FIXM parser.
    """
    entries: list[dict[str, Any]] = []
    for word in value.upper().split():
        match = re.fullmatch(r"(.+?)(\d{2})(\d{2})", word)
        if not match or int(match[3]) >= 60:
            warnings.append(f"Item 18 EET/: entry '{word}' is not a location followed by HHMM.")
            continue
        location, hours, minutes = match[1], int(match[2]), int(match[3])
        longitude = re.fullmatch(r"(\d{2,3})([EW])", location)
        try:
            coordinate = parse_coordinate(location)
        except ValueError:
            warnings.append(f"Item 18 EET/: coordinate '{location}' is out of range.")
            continue
        if coordinate is not None:
            kind, name = "point", f"{coordinate[0]} {coordinate[1]}"
        elif longitude and int(longitude[1]) <= 180:
            kind, name = "longitude", str(-float(longitude[1]) if longitude[2] == "W" else float(longitude[1]))
        elif re.fullmatch(r"[A-Z]{4}", location):
            kind, name = "region", location
        elif re.fullmatch(r"[A-Z]{2,5}", location):
            kind, name = "point", location
        else:
            warnings.append(f"Item 18 EET/: unrecognised location '{location}' in '{word}'.")
            continue
        entries.append({"location_type": kind, "location": name, "elapsed_s": hours * 3600 + minutes * 60})
    return entries


def _hhmm(text: str, what: str, warnings: list[str]) -> Optional[tuple[int, int]]:
    hours, minutes = int(text[:2]), int(text[2:])
    if minutes >= 60 or (what == "EOBT" and hours > 23):
        warnings.append(f"Invalid {what} '{text}'.")
        return None
    return hours, minutes


def _aerodrome_point(
    icao: str,
    entry: Optional[dict[str, Any]],
    navdata: Navdata,
    warnings: list[str],
    role: str,
) -> tuple[RoutePoint, Optional[float]]:
    """Route point for departure/destination: Item 18 coordinates for ZZZZ/AFIL, else navdata."""
    point = RoutePoint(name=icao, kind="airport", resolved=False, source="file", role=role.lower())
    elev = None
    nav = None if icao in ("ZZZZ", "AFIL") else navdata.lookup(icao)
    if nav is not None:
        point.lat, point.lon, point.source = nav.lat, nav.lon, "navdata"
        elev = nav.elev_m
    elif entry is not None and entry["lat"] is not None:
        point.lat, point.lon = entry["lat"], entry["lon"]
    point.resolved = point.lat is not None
    if not point.resolved:
        reason = "no DEP/ coordinates in Item 18" if role == "Departure" else "no DEST/ coordinates in Item 18"
        warnings.append(f"{role} aerodrome {icao}: no coordinates ({reason} and not in navdata).")
    return point, elev


def parse_fpl2012(data: bytes | str | Path, navdata: Navdata | None = None) -> FlightModel:
    navdata = navdata if navdata is not None else Navdata()
    warnings: list[str] = []
    raw_fields: dict[str, Any] = {}

    items = split_items(_decode(data), warnings)
    item18 = parse_item18(items[18], warnings)
    capabilities = _capabilities(items[10], item18)
    warnings.extend(capabilities.consistency_warnings())

    callsign, _, ssr = items[7].partition("/")
    raw_fields["item7"] = {"value": items[7]}
    if ssr:
        raw_fields["item7/ssr"] = {"value": ssr}
    for number in (8, 9, 10, 13, 15, 16, 18, 19):
        if number in items:
            raw_fields[f"item{number}"] = {"value": items[number]}
    for key, value in item18.items():
        raw_fields[f"item18/{key}"] = {"value": value}

    aircraft_match = re.fullmatch(r"(\d{0,2})([A-Z][A-Z0-9]{1,3})/([LMHJ])", items[9])
    aircraft = Aircraft(
        type=aircraft_match[2],
        count=int(aircraft_match[1]) if aircraft_match[1] else None,
        wake_category=aircraft_match[3],
        approach_category=item18.get("PER"),
    )

    # departure / destination
    icao_dep, eobt_text = items[13][:4], items[13][4:]
    dest_parts = items[16].split()
    icao_dest, eet_text = dest_parts[0][:4], dest_parts[0][4:]
    alternates = dest_parts[1:]

    dep_entries = _parse_locations(item18.get("DEP", ""), navdata, warnings, "DEP") if "DEP" in item18 else []
    dest_entries = _parse_locations(item18.get("DEST", ""), navdata, warnings, "DEST") if "DEST" in item18 else []
    for label, entries in (("DEP", dep_entries), ("DEST", dest_entries)):
        if len(entries) > 1:
            warnings.append(f"Item 18 {label}/ contains more than one location; the first is used.")
    dep_entry = dep_entries[0] if dep_entries else None
    dest_entry = dest_entries[0] if dest_entries else None

    eobt = None
    hhmm = _hhmm(eobt_text, "EOBT", warnings)
    dof = item18.get("DOF")
    if hhmm is not None:
        if dof and re.fullmatch(r"\d{6}", dof):
            try:
                eobt = datetime(2000 + int(dof[:2]), int(dof[2:4]), int(dof[4:]), hhmm[0], hhmm[1], tzinfo=timezone.utc)
            except ValueError:
                warnings.append(f"Invalid DOF/{dof}; EOBT date unknown.")
        else:
            warnings.append("No valid DOF/ in Item 18: the date of the EOBT is unknown.")

    dep_point, dep_elev = _aerodrome_point(icao_dep, dep_entry, navdata, warnings, "Departure")
    dest_point, dest_elev = _aerodrome_point(icao_dest, dest_entry, navdata, warnings, "Destination")

    total_eet_s = None
    eet = _hhmm(eet_text, "EET", warnings)
    if eet is not None:
        total_eet_s = eet[0] * 3600 + eet[1] * 60

    altn_entries = _parse_locations(item18["ALTN"], navdata, warnings, "ALTN") if "ALTN" in item18 else []
    alternates_info: list[dict[str, Any]] = []
    free = list(altn_entries)
    for icao in alternates:
        info: dict[str, Any] = {"aerodrome": icao, "name": None, "lat": None, "lon": None}
        nav = None if icao in ("ZZZZ", "AFIL") else navdata.lookup(icao)
        if nav is not None:
            info["lat"], info["lon"] = nav.lat, nav.lon
        elif free:
            entry = free.pop(0)
            info.update(name=entry["name"], lat=entry["lat"], lon=entry["lon"])
        alternates_info.append(info)

    departure = Departure(
        aerodrome=icao_dep,
        eobt=eobt,
        name=dep_entry["name"] if dep_entry else None,
        lat=dep_point.lat,
        lon=dep_point.lon,
        elev_m=dep_elev,
    )
    destination = Destination(
        aerodrome=icao_dest,
        alternates=alternates,
        name=dest_entry["name"] if dest_entry else None,
        lat=dest_point.lat,
        lon=dest_point.lon,
        elev_m=dest_elev,
        alternates_info=alternates_info,
    )

    # route
    route = tokenize_route(items[15], frozenset(navdata.airways))
    warnings.extend(route.warnings)
    points, truncated, route_warnings = resolve_route(route, dep_point, dest_point, navdata)
    warnings.extend(route_warnings)
    cruise = Cruise()
    if route.initial:
        cruise = Cruise(
            speed_mps=route.initial.get("speed_mps"),
            speed_mach=route.initial.get("speed_mach"),
            speed_raw=route.initial["speed_raw"],
            level_m=route.initial.get("level_m"),
            level_raw=route.initial["level_raw"],
        )

    return FlightModel(
        source_format="FPL2012",
        identification=Identification(
            callsign=callsign,
            operator=item18.get("OPR"),
            registration=item18.get("REG"),
            aircraft_address=item18.get("CODE"),
            ssr_code=ssr_match[1] if (ssr_match := re.fullmatch(r"[ABC]?(\d{4})", ssr)) else None,
            originator=item18.get("ORGN"),
        ),
        flight_rules=items[8][0],
        flight_type=items[8][1],
        aircraft=aircraft,
        capabilities=capabilities,
        departure=departure,
        destination=destination,
        cruise=cruise,
        total_eet_s=total_eet_s,
        remarks=item18.get("RMK"),
        route_text=items[15],
        points=points,
        truncated=truncated,
        route_changes=derive_route_changes(points),
        estimated_elapsed_times=_parse_eet(item18["EET"], warnings) if "EET" in item18 else [],
        warnings=warnings,
        raw_fields=raw_fields,
    )
