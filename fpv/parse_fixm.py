from collections import Counter
from collections.abc import Callable
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re

from lxml import etree

from .errors import FlightPlanParseError, NotFixmDocumentError
from .geo import FT_M, KT_MPS, destination_point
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
from .parse_fpl2012 import _aerodrome_point
from .route import derive_route_changes, resolve_route, tokenize_route


FFICE_NS = "http://www.fixm.aero/app/ffice/1.1"
FB_NS = "http://www.fixm.aero/base/4.3"
FX_NS = "http://www.fixm.aero/flight/4.3"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
NS = {"ffice": FFICE_NS, "fb": FB_NS, "fx": FX_NS}
STANDARD_NS = frozenset(NS.values())

# namespace URI -> friendly name; empty by default
EXTENSION_REGISTRY: dict[str, str] = {}


def _q(ns: str, local: str) -> str:
    return f"{{{ns}}}{local}"


def _is_element(node) -> bool:
    return isinstance(node.tag, str)


def _local(node) -> str:
    return etree.QName(node).localname


def _raw_fields(node, prefix: str = "") -> dict[str, dict[str, str]]:
    """Flatten Core content to {path: {"value", "uom"?}}; extension content is excluded.

    The path is relative to ffice:flight; a 1-based index is added only for repeated siblings.
    """
    children = [
        child for child in node
        if _is_element(child)
        and _local(child) != "extension"
        and etree.QName(child).namespace in STANDARD_NS
    ]
    totals = Counter(child.tag for child in children)
    seen: Counter = Counter()
    fields: dict[str, dict[str, str]] = {}
    for child in children:
        name = _local(child)
        if totals[child.tag] > 1:
            seen[child.tag] += 1
            name = f"{name}[{seen[child.tag]}]"
        path = f"{prefix}{name}"
        if child.text and child.text.strip():
            entry = {"value": child.text.strip()}
            if child.get("uom"):
                entry["uom"] = child.get("uom")
            fields[path] = entry
        fields.update(_raw_fields(child, f"{path}/"))
    return fields


def _element_path(element, root) -> str:
    """Slash-separated local names of the ancestors of element, excluding the root."""
    ancestors = [a for a in element.iterancestors() if a is not root]
    return "/".join(_local(a) for a in reversed(ancestors))


def _resolve_qname(element, value: str) -> tuple[str, str | None]:
    """Resolve a QName attribute value with the in-scope namespaces of element."""
    value = value.strip()
    prefix, sep, local = value.partition(":")
    if not sep:
        prefix, local = None, value
    namespace = element.nsmap.get(prefix)
    if namespace is None:
        return value, None
    return _q(namespace, local), namespace


def _leaves(element, prefix: str = "") -> list[dict[str, str]]:
    leaves: list[dict[str, str]] = []
    for child in element:
        if not _is_element(child):
            continue
        path = f"{prefix}{_local(child)}"
        if any(_is_element(grandchild) for grandchild in child):
            leaves.extend(_leaves(child, f"{path}/"))
        elif child.text and child.text.strip():
            leaves.append({"path": path, "value": child.text.strip()})
    return leaves


def _snippet(element) -> str:
    copy = deepcopy(element)
    etree.indent(copy, space="  ")
    return etree.tostring(copy, encoding="unicode", with_tail=False)


def _collect_extensions(root, warnings: list[str]) -> list[dict]:
    entries: list[dict] = []

    def walk(node, inside_extension: bool) -> None:
        for child in node:
            if not _is_element(child):
                continue
            namespace = etree.QName(child).namespace
            path = _element_path(child, root)
            if _local(child) == "extension":
                has_content = any(_is_element(c) for c in child)
                xsi_type = child.get(_q(XSI_NS, "type"))
                if xsi_type or has_content:
                    type_name = ext_namespace = None
                    if xsi_type:
                        type_name, ext_namespace = _resolve_qname(child, xsi_type)
                        if ext_namespace is None:
                            warnings.append(
                                f"Extension at {path}: cannot resolve xsi:type '{xsi_type}'."
                            )
                    else:
                        warnings.append(f"Extension at {path} has no xsi:type.")
                    if ext_namespace is None:
                        first = next((c for c in child if _is_element(c)), None)
                        ext_namespace = etree.QName(first).namespace if first is not None else None
                    entries.append({
                        "kind": "extension",
                        "namespace": ext_namespace,
                        "namespace_name": EXTENSION_REGISTRY.get(ext_namespace, ext_namespace),
                        "type": type_name,
                        "path": path,
                        "xml_snippet": _snippet(child),
                        "leaves": _leaves(child),
                    })
                walk(child, True)
            elif namespace not in STANDARD_NS and not inside_extension:
                warnings.append(f"Non-standard element {{{namespace}}}{_local(child)} at {path}.")
                leaves = _leaves(child)
                if not any(_is_element(c) for c in child) and child.text and child.text.strip():
                    leaves = [{"path": _local(child), "value": child.text.strip()}]
                entries.append({
                    "kind": "non_standard",
                    "namespace": namespace,
                    "namespace_name": EXTENSION_REGISTRY.get(namespace, namespace),
                    "type": None,
                    "path": path,
                    "xml_snippet": _snippet(child),
                    "leaves": leaves,
                })
            else:
                walk(child, inside_extension)

    walk(root, False)
    return entries


def _text(parent, path: str) -> str | None:
    node = parent.find(path, NS)
    if node is None:
        return None
    value = node.text
    return value.strip() if value and value.strip() else None


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value else None
    except ValueError:
        return None


def _datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _duration_seconds(value: str | None) -> int | None:
    if not value:
        return None
    match = re.fullmatch(
        r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:[.,]\d+)?)S)?)?",
        value.strip(),
    )
    if not match:
        return None
    years, months, days, hours, minutes, seconds = match.groups()
    return int(
        (int(years or 0) * 365 + int(months or 0) * 30 + int(days or 0)) * 86400
        + int(hours or 0) * 3600
        + int(minutes or 0) * 60
        + float((seconds or "0").replace(",", "."))
    )


def _split_codes(parent, tag: str) -> list[str]:
    value = _text(parent, tag)
    return value.split() if value else []


# capability elements (relative to fx:aircraft/fx:capabilities) that map to Capabilities fields
_CAPABILITY_PATHS = frozenset({
    "standardCapabilities",
    "communication/communicationCapabilityCode",
    "communication/datalinkCommunicationCapabilityCode",
    "communication/otherCommunicationCapabilities",
    "communication/otherDatalinkCapabilities",
    "communication/selectiveCallingCode",
    "navigation/navigationCapabilityCode",
    "navigation/performanceBasedCode",
    "navigation/otherNavigationCapabilities",
    "surveillance/surveillanceCapabilityCode",
    "surveillance/otherSurveillanceCapabilities",
})


def _all_texts(parent, path: str) -> list[str]:
    return [
        node.text.strip() for node in parent.findall(path, NS) if node.text and node.text.strip()
    ]


def _capabilities(flight) -> Capabilities:
    """Same fields and normalisation as the FPL2012 parser (Item 10 and the Item 18 keys STS NAV COM DAT SUR SEL PBN)."""
    node = flight.find("fx:aircraft/fx:capabilities", NS)
    if node is None:
        node = etree.Element("capabilities")

    def codes(path: str) -> list[str]:
        return sorted_codes(code for text in _all_texts(node, path) for code in text.split())

    def free_text(path: str) -> str | None:
        return " ".join(" ".join(_all_texts(node, path)).split()) or None

    unmapped = {
        path: entry["value"]
        for path, entry in _raw_fields(node).items()
        if re.sub(r"\[\d+\]", "", path) not in _CAPABILITY_PATHS
    }
    nav = codes("fx:navigation/fx:navigationCapabilityCode")
    other_nav_text = free_text("fx:navigation/fx:otherNavigationCapabilities")
    other_nav_codes = sorted_codes((other_nav_text or "").split())
    known_other_nav = [code for code in other_nav_codes if code in {"R"}]
    nav = sorted_codes([*nav, *known_other_nav])
    if known_other_nav:
        remaining_other_nav = sorted(
            code for code in other_nav_codes if code not in known_other_nav
        )
        other_nav_text = " ".join(remaining_other_nav) or None

    return Capabilities(
        comm=codes("fx:communication/fx:communicationCapabilityCode"),
        datalink=codes("fx:communication/fx:datalinkCommunicationCapabilityCode"),
        nav=nav,
        pbn=codes("fx:navigation/fx:performanceBasedCode"),
        surveillance=codes("fx:surveillance/fx:surveillanceCapabilityCode"),
        standard=node.find("fx:standardCapabilities", NS) is not None,
        other_comm=free_text("fx:communication/fx:otherCommunicationCapabilities"),
        other_datalink=free_text("fx:communication/fx:otherDatalinkCapabilities"),
        other_nav=other_nav_text,
        other_surveillance=free_text("fx:surveillance/fx:otherSurveillanceCapabilities"),
        special_handling=[c for text in _all_texts(flight, "fx:specialHandling") for c in text.split()],
        selcal=free_text("fx:communication/fx:selectiveCallingCode"),
        other=unmapped,
    )


def _combine_iata(flight) -> str | None:
    iata = flight.find("fx:flightIdentification/fx:iataFlightDesignator", NS)
    if iata is None:
        return None
    operator = _text(iata, "fx:iataOperatorCode")
    number = _text(iata, "fx:flightNumber")
    if operator and number:
        return f"{operator}{number}"
    return operator or number


def _distance(value: str | None, uom: str | None) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    normalized = (uom or "").upper()
    if normalized == "M":
        return number
    if normalized == "KM":
        return number * 1000.0
    if normalized == "NM":
        return number * 1852.0
    if normalized == "FT":
        return number * 0.3048
    return None


def _level_m(node) -> tuple[float | None, str | None]:
    """Metres and raw text of a flightLevel (uom FL) or altitude element."""
    raw = node.text.strip() if node.text else None
    uom = (node.get("uom") or "").upper()
    if _local(node) == "flightLevel":
        meters = _distance(raw, "FT" if uom == "FL" else uom)
        if meters is not None and uom == "FL":
            meters *= 100.0
        return meters, raw
    return _distance(raw, uom), raw


def _level_node(parent):
    """First flightLevel / altitude child of a choice element (base or flight namespace)."""
    if parent is None:
        return None
    for local in ("flightLevel", "altitude"):
        for prefix in ("fb", "fx"):
            node = parent.find(f"{prefix}:{local}", NS)
            if node is not None:
                return node
    return None


def _choice_level(parent) -> tuple[float | None, str | None]:
    """Level from a choice element holding flightLevel or altitude (base or flight namespace)."""
    node = _level_node(parent)
    return _level_m(node) if node is not None else (None, None)


def _level_raw(node, metres: float) -> str:
    """Item 15 style level group for a flightLevel/altitude node: F310, A100 (100 ft), M0100 (10 m)."""
    if _local(node) == "flightLevel" or (node.get("uom") or "").upper() == "FT":
        return f"{'F' if _local(node) == 'flightLevel' else 'A'}{round(metres / (100 * FT_M)):03d}"
    return f"M{round(metres / 10):04d}"


def _altitude(element) -> tuple[float | None, str | None]:
    node = element.find(".//fx:level/fb:altitude", NS)
    if node is None:
        node = element.find(".//fx:level/fb:flightLevel", NS)
    return _level_m(node) if node is not None else (None, None)


def _position(node) -> tuple[float, float] | None:
    """(lat, lon) from a GeographicalPositionType element (fb:pos = 'lat lon')."""
    pos = node.find("fb:pos", NS) if node is not None else None
    if pos is None or not pos.text:
        return None
    parts = pos.text.split()
    try:
        return float(parts[0]), float(parts[1])
    except (ValueError, IndexError):
        return None


def _relative_position(node, warnings: list[str], label: str) -> tuple[float, float] | None:
    """Position of a fb:RelativePointType: its own fb:position, else bearing/distance from the reference navaid."""
    given = _position(node.find("fb:position", NS))
    if given is not None:
        return given
    reference = _position(node.find("fb:referencePoint/fb:position", NS))
    bearing, distance = node.find("fb:bearing", NS), node.find("fb:distance", NS)
    try:
        degrees = float(bearing.text)
        metres = _distance(distance.text.strip(), distance.get("uom"))
    except (AttributeError, TypeError, ValueError):
        metres = None
    if reference is None or metres is None or (bearing.get("uom") or "DEG").upper() != "DEG":
        warnings.append(f"{label}: relative point cannot be resolved (no position, or no usable reference/bearing/distance).")
        return None
    if "MAGNETIC" in (bearing.get("zeroBearingType") or "").upper():
        warnings.append(f"{label}: magnetic variation ignored, bearing used as true.")
    return destination_point(reference[0], reference[1], degrees, metres)


def _aerodrome(node, warnings: list[str], label: str) -> dict:
    """{aerodrome, name, lat, lon} of an AerodromeReferenceType element.

    Without a locationIndicator but with a name or position the aerodrome is ZZZZ, as in Item 13/16.
    """
    info = {"aerodrome": None, "name": None, "lat": None, "lon": None}
    if node is None:
        return info
    info["aerodrome"] = _text(node, "fb:locationIndicator")
    info["name"] = _text(node, "fb:name")
    position = _position(node.find("fb:referencePoint", NS))
    relative = node.find("fb:referenceRelativePoint", NS)
    if position is None and relative is not None:
        position = _relative_position(relative, warnings, label)
    if position is not None:
        info["lat"], info["lon"] = position
    if info["aerodrome"] is None and (info["name"] or position is not None):
        info["aerodrome"] = "ZZZZ"
    return info


def _speed_fields(node) -> dict:
    """speed_raw plus speed_mps (KT, KM_H) or speed_mach (MACH) of a speed element."""
    raw = node.text.strip() if node.text else None
    uom = (node.get("uom") or "").upper()
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return {}
    result = {"speed_raw": f"{value:g} {uom}".strip()}
    if uom == "KT":
        result["speed_mps"] = value * KT_MPS
    elif uom == "KM_H":
        result["speed_mps"] = value / 3.6
    elif uom == "MACH":
        result["speed_mach"] = value
    return result


def _speed_level_change(node, label: str, warnings: list[str]) -> dict:
    """fx:routeChange/fx:speed/fx:speed and fx:level/fx:level: the counterpart of Item 15 'POINT/N0420F310'.

    Same keys as the FPL2012 side: speed_raw, speed_mps | speed_mach, level_raw, level_m.
    """
    result: dict = {}
    speed = node.find("fx:speed/fx:speed", NS)
    if speed is not None:
        fields = _speed_fields(speed)
        if "speed_mps" in fields or "speed_mach" in fields:
            result.update(fields)
        else:
            warnings.append(f"Speed change at {label}: unusable value or unit ('{(speed.text or '').strip()}' "
                            f"{speed.get('uom') or 'no unit'}); ignored.")
    level = _level_node(node.find("fx:level/fx:level", NS))
    if level is not None:
        metres, _ = _level_m(level)
        if metres is not None:
            result.update(level_raw=_level_raw(level, metres), level_m=metres)
        else:
            warnings.append(f"Level change at {label}: unusable value or unit ('{(level.text or '').strip()}' "
                            f"{level.get('uom') or 'no unit'}); ignored.")
    for kind in ("speed", "level"):
        activation = _text(node, f"fx:{kind}/fx:activation")
        if activation == "PLAN_TO_ATTAIN":
            # Item 15 only knows the point where the change commences
            result[f"{kind}_activation"] = activation
            warnings.append(f"{kind.capitalize()} change at {label} is planned to be attained there, not commenced: "
                            "FPL2012 has no equivalent; the change is applied from this point on.")
    return result


def _cruise_climb(node) -> dict:
    """fx:cruiseClimbStart: speed, lower level and upper level (or 'at or above')."""
    result: dict = {}
    speed = node.find("fx:speed", NS)
    if speed is not None:
        result.update(_speed_fields(speed))
    lower, lower_raw = _choice_level(node.find("fx:lowerLevel", NS))
    if lower_raw is not None:
        result["lower_level_m"] = lower
    upper_node = node.find("fx:upperLevel", NS)
    upper, upper_raw = _choice_level(upper_node)
    if upper_raw is not None:
        result["upper_level_m"] = upper
    elif upper_node is not None and upper_node.find("fx:atOrAbove", NS) is not None:
        result["upper_at_or_above"] = True
    return result


def _point_name(node) -> str | None:
    """Readable name of a fb:SignificantPointChoiceType element; a position is written as 'lat lon' decimal degrees."""
    for path in ("fb:designatedPoint/fb:designator", "fb:aerodromeReferencePoint/fb:locationIndicator",
                 "fb:navaid/fb:designator"):
        value = _text(node, path)
        if value:
            return value
    position = _position(node.find("fb:position", NS))
    return f"{position[0]} {position[1]}" if position else None


def _elapsed_times(route_information) -> list[dict]:
    result = []
    for node in route_information.findall("fx:estimatedElapsedTime", NS):
        location = node.find("fx:location", NS)
        kind = value = None
        if location is not None:
            for candidate in ("region", "longitude"):
                text = _text(location, f"fx:{candidate}")
                if text:
                    kind, value = candidate, text
            if kind == "longitude":
                try:
                    value = str(float(value))
                except ValueError:
                    pass
            point = location.find("fx:point", NS)
            if kind is None and point is not None:
                kind, value = "point", _point_name(point)
        result.append({
            "location_type": kind,
            "location": value,
            "elapsed_s": _duration_seconds(_text(node, "fx:elapsedTime")),
        })
    return result


def _met(element) -> dict[str, float] | None:
    met = element.find("fx:point4D/fx:metData", NS)
    if met is None:
        return None
    result: dict[str, float] = {}
    mappings = (
        ("fx:temperature", "temp_c", "C"),
        ("fx:windDirection", "wind_dir_deg", "DEG"),
        ("fx:windSpeed", "wind_speed_mps", "M_SEC"),
    )
    for path, key, expected_uom in mappings:
        node = met.find(path, NS)
        if node is None or node.text is None:
            continue
        try:
            number = float(node.text.strip())
        except ValueError:
            continue
        uom = (node.get("uom") or "").upper()
        if key == "wind_speed_mps" and uom == "KT":
            number *= KT_MPS
        elif key == "temp_c" and uom not in {"C", ""}:
            continue
        elif key == "wind_dir_deg" and uom not in {"DEG", ""}:
            continue
        result[key] = number
    return result or None


def parse_fixm(
    data: bytes | str | Path, navdata: Navdata | Callable[[], Navdata] | None = None
) -> FlightModel:
    """navdata (or a function returning it) is only needed for a route given as routeText without elements."""
    if isinstance(data, Path):
        xml_bytes = data.read_bytes()
    elif isinstance(data, str):
        xml_bytes = data.encode("utf-8")
        if not data.lstrip().startswith("<") and len(data) < 260:
            try:
                if Path(data).is_file():
                    xml_bytes = Path(data).read_bytes()
            except (OSError, ValueError):
                pass
    else:
        xml_bytes = data

    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_bytes, parser)
    except etree.XMLSyntaxError as exc:
        line = getattr(exc, "lineno", None)
        where = f" at line {line}" if line else ""
        raise FlightPlanParseError(f"XML syntax error{where}: {exc.msg}", line=line) from exc
    if root.getroottree().docinfo.doctype:
        raise FlightPlanParseError("XML documents containing a DOCTYPE are not supported.")
    if root.tag != _q(FFICE_NS, "FficeMessage"):
        raise NotFixmDocumentError(
            f"Not a FIXM document: root element is {root.tag}, expected ffice:FficeMessage."
        )

    flight = root.find("ffice:flight", NS)
    if flight is None:
        raise FlightPlanParseError("FIXM message does not contain ffice:flight.")

    warnings: list[str] = []
    raw_fields: dict[str, dict[str, str]] = {}
    extensions = _collect_extensions(root, warnings)

    identification = Identification(
        callsign=_text(flight, "fx:flightIdentification/fx:aircraftIdentification"),
        operator=_text(flight, "fx:operator/fb:designatorIcao"),
        iata_designator=_combine_iata(flight),
        gufi=_text(flight, "fx:flightIdentification/fx:gufi"),
        registration=_text(flight, "fx:aircraft/fx:registration"),
        aircraft_address=_text(flight, "fx:aircraft/fx:aircraftAddress"),
        ssr_code=_text(flight, "fx:enRoute/fx:currentModeACode"),
        originator=_text(flight, "fx:flightPlanOriginator/fb:name"),
    )

    aircraft = Aircraft(
        type=_text(flight, "fx:aircraft/fx:aircraftType/fx:icaoAircraftTypeDesignator"),
        count=_int(_text(flight, "fx:aircraft/fx:aircraftType/fx:aircraftCount")),
        wake_category=_text(flight, "fx:aircraft/fx:wakeTurbulence"),
        approach_category=_text(flight, "fx:aircraft/fx:aircraftApproachCategory"),
    )

    capabilities = _capabilities(flight)
    warnings.extend(capabilities.consistency_warnings())
    dep_info = _aerodrome(flight.find("fx:departure/fx:departureAerodrome", NS), warnings, "Departure aerodrome")
    dest_info = _aerodrome(flight.find("fx:arrival/fx:destinationAerodrome", NS), warnings, "Destination aerodrome")
    alternates_info = [
        _aerodrome(node, warnings, "Alternate aerodrome")
        for node in flight.findall("fx:arrival/fx:destinationAerodromeAlternate", NS)
    ]
    alternates_info = [info for info in alternates_info if info["aerodrome"]]
    departure = Departure(
        aerodrome=dep_info["aerodrome"],
        eobt=_datetime(_text(flight, "fx:departure/fx:estimatedOffBlockTime")),
        name=dep_info["name"],
        lat=dep_info["lat"],
        lon=dep_info["lon"],
    )
    destination = Destination(
        aerodrome=dest_info["aerodrome"],
        alternates=[info["aerodrome"] for info in alternates_info],
        name=dest_info["name"],
        lat=dest_info["lat"],
        lon=dest_info["lon"],
        alternates_info=alternates_info,
    )

    route_group = flight.find("fx:routeTrajectoryGroup/fx:desired", NS)
    if route_group is None:
        for candidate in ("filed", "agreed"):
            route_group = flight.find(f"fx:routeTrajectoryGroup/fx:{candidate}", NS)
            if route_group is not None:
                warnings.append(f"Using routeTrajectoryGroup/{candidate}; desired route is absent.")
                break

    points: list[RoutePoint] = []
    truncated = False
    time_inputs: list[tuple[datetime | None, int | None]] = []
    if route_group is not None:
        for element in route_group.findall("fx:element", NS):
            start = element.find("fx:elementStartPoint", NS)
            name = None
            kind = "trajectory_point"
            if start is not None:
                aerodrome = start.find("fb:aerodromeReferencePoint/fb:locationIndicator", NS)
                designated = start.find("fb:designatedPoint/fb:designator", NS)
                if aerodrome is not None and aerodrome.text:
                    name = aerodrome.text.strip()
                    kind = "airport"
                elif designated is not None and designated.text:
                    name = designated.text.strip()
                    kind = "fix"

            position = element.find("fx:point4D/fx:position/fb:pos", NS)
            lat = lon = None
            if position is not None and position.text:
                parts = position.text.strip().split()
                if len(parts) >= 2:
                    try:
                        lat, lon = float(parts[0]), float(parts[1])
                    except ValueError:
                        lat = lon = None

            altitude, altitude_raw = _altitude(element)
            properties = [
                node.text.strip()
                for node in element.findall("fx:point4D/fx:pointProperty/fx:propertyType", NS)
                if node.text and node.text.strip()
            ]

            time_node = element.find("fx:point4D/fx:time", NS)
            absolute_time = None
            relative_s = None
            if time_node is not None:
                absolute = time_node.find("fx:absoluteTime", NS)
                relative = time_node.find("fx:relativeTimeFromInitialPredictionPoint", NS)
                if absolute is not None and absolute.text:
                    absolute_time = _datetime(absolute.text)
                if relative is not None and relative.text:
                    relative_s = _duration_seconds(relative.text)
            time_inputs.append((absolute_time, relative_s))
            along_node = element.find("fx:alongRouteDistance", NS)
            along = _distance(
                along_node.text.strip() if along_node is not None and along_node.text else None,
                along_node.get("uom") if along_node is not None else None,
            )

            segment: dict[str, object] = {}
            segment_node = element.find("fx:routeDesignatorToNextElement", NS)
            if segment_node is not None:
                sid = segment_node.find("fx:standardInstrumentDeparture/fb:designator", NS)
                star = segment_node.find("fx:standardInstrumentArrival/fb:designator", NS)
                airway = segment_node.find("fx:routeDesignator", NS)
                other = segment_node.find("fx:otherRouteDesignator", NS)
                if sid is not None:
                    segment = {"type": "SID", "designator": sid.text.strip() if sid.text else None}
                elif star is not None:
                    segment = {"type": "STAR", "designator": star.text.strip() if star.text else None}
                elif airway is not None:
                    segment = {"type": "AIRWAY", "designator": airway.text.strip() if airway.text else None}
                elif other is not None:
                    segment = {"type": "DCT", "designator": other.text.strip() if other.text else None}

            change: dict = {}
            rules = _text(element, "fx:flightRulesChange")
            if rules:
                change["rules"] = rules.upper()
                if change["rules"] not in ("IFR", "VFR"):
                    warnings.append(f"Unknown flightRulesChange '{rules}' at {name or 'an unnamed element'}.")
            climb = element.find("fx:routeChange/fx:cruiseClimbStart", NS)
            if climb is not None:
                change["cruise_climb"] = _cruise_climb(climb)
                warnings.append(f"Cruise climb at {name or 'an unnamed element'} is not drawn.")
            route_change = element.find("fx:routeChange", NS)
            if route_change is not None:
                change.update(_speed_level_change(route_change, name or "an unnamed element", warnings))
            indicator = _text(element, "fx:routeTruncationIndicator")
            if indicator == "ROUTE_TRUNCATION":
                truncated = True
            elif indicator:
                warnings.append(f"Unknown routeTruncationIndicator '{indicator}'.")

            points.append(RoutePoint(
                name=name,
                kind=kind,
                lat=lat,
                lon=lon,
                alt_m=altitude,
                alt_is_estimated=False,
                time_utc=None,
                time_is_estimated=True,
                along_route_m=along,
                segment_to_next=segment,
                properties=properties,
                met=_met(element),
                change=change or None,
                resolved=lat is not None and lon is not None,
                source="file",
            ))

    # Roles: first / last aerodromeReferencePoint are departure / destination.
    airport_indexes = [i for i, p in enumerate(points) if p.kind == "airport"]
    if len(airport_indexes) >= 2:
        points[airport_indexes[0]].role = "departure"
        points[airport_indexes[-1]].role = "destination"
    elif airport_indexes:
        only = points[airport_indexes[0]]
        if only.name == destination.aerodrome and only.name != departure.aerodrome:
            only.role = "destination"
        elif only.name == departure.aerodrome:
            only.role = "departure"

    # Relative times count from the initial prediction point, i.e. the first point's absolute time.
    anchor = time_inputs[0][0] if time_inputs else None
    unanchored = False
    for point, (absolute_time, relative_s) in zip(points, time_inputs):
        if absolute_time is not None:
            point.time_utc = absolute_time
        elif relative_s is not None:
            if anchor is None:
                unanchored = True
            else:
                point.time_utc = anchor + timedelta(seconds=relative_s)
        point.time_is_estimated = point.time_utc is None
    if unanchored:
        warnings.append("Relative times found but no absolute time for the initial prediction point.")

    route_information = route_group.find("fx:routeInformation", NS) if route_group is not None else None
    cruise_level = route_information.find("fx:cruisingLevel/fb:flightLevel", NS) if route_information is not None else None
    cruise_speed = route_information.find("fx:cruisingSpeed", NS) if route_information is not None else None
    level_m = level_raw = None
    if cruise_level is not None:
        level_raw = cruise_level.text.strip() if cruise_level.text else None
        try:
            level_m = float(level_raw) * 100 * 0.3048
        except (TypeError, ValueError):
            level_m = None

    speed_mps = speed_raw = None
    if cruise_speed is not None:
        speed_raw = cruise_speed.text.strip() if cruise_speed.text else None
        uom = (cruise_speed.get("uom") or "").upper()
        try:
            speed = float(speed_raw)
        except (TypeError, ValueError):
            speed = None
        if speed is not None:
            if uom == "KT":
                speed_mps = speed * KT_MPS
            elif uom == "KM_H":
                speed_mps = speed / 3.6
            else:
                warnings.append(f"Unknown cruising speed UOM: {uom or 'missing'}.")

    total_eet_s = None
    if route_information is not None:
        eet = route_information.find("fx:totalEstimatedElapsedTime", NS)
        if eet is not None:
            total_eet_s = _duration_seconds(eet.text)

    takeoff_mass = None
    takeoff_node = route_group.find("fx:takeoffMass", NS) if route_group is not None else None
    if takeoff_node is not None:
        uom = (takeoff_node.get("uom") or "").upper()
        try:
            value = float(takeoff_node.text.strip())
        except (TypeError, ValueError, AttributeError):
            value = None
        if uom in {"KG", ""}:
            takeoff_mass = value
        elif uom == "LB":
            takeoff_mass = value * 0.45359237 if value is not None else None
        else:
            warnings.append(f"Unknown takeoff mass UOM: {uom}.")

    raw_fields.update(_raw_fields(flight))

    cruise = Cruise(
        speed_mps=speed_mps,
        speed_raw=f"{float(speed_raw):g} KT" if speed_raw else None,
        level_m=level_m,
        level_raw=f"F{level_raw}" if level_raw else None,
    )

    route_text = _text(route_information, "fx:routeText") if route_information is not None else None
    elapsed_times = _elapsed_times(route_information) if route_information is not None else []

    route_from_text = False
    if not points and route_text:
        nav = navdata() if callable(navdata) else (navdata if navdata is not None else Navdata())
        route = tokenize_route(route_text, frozenset(nav.airways), require_initial=False)
        warnings.extend(route.warnings)
        dep_point, _ = _aerodrome_point(departure.aerodrome or "ZZZZ", dep_info, nav, warnings, "Departure")
        dest_point, _ = _aerodrome_point(destination.aerodrome or "ZZZZ", dest_info, nav, warnings, "Destination")
        points, text_truncated, route_warnings = resolve_route(route, dep_point, dest_point, nav)
        warnings.extend(route_warnings)
        truncated = truncated or text_truncated
        for point in points:
            point.alt_is_estimated = point.time_is_estimated = True
        if route.initial and cruise.speed_mps is None and cruise.level_m is None:
            cruise = Cruise(
                speed_mps=route.initial.get("speed_mps"),
                speed_mach=route.initial.get("speed_mach"),
                speed_raw=route.initial["speed_raw"],
                level_m=route.initial.get("level_m"),
                level_raw=route.initial["level_raw"],
            )
        route_from_text = True
        warnings.append(
            "FIXM contains a route text but no trajectory elements: the route was built from the text; "
            "altitudes and times are unknown and SID/STAR are not expanded."
        )

    return FlightModel(
        source_format="FIXM",
        identification=identification,
        flight_rules=_text(flight, "fx:flightRulesCategory"),
        flight_type=_text(flight, "fx:flightType"),
        aircraft=aircraft,
        capabilities=capabilities,
        departure=departure,
        destination=destination,
        cruise=cruise,
        total_eet_s=total_eet_s,
        takeoff_mass_kg=takeoff_mass,
        remarks=_text(flight, "fx:remarks"),
        route_text=route_text,
        points=points,
        truncated=truncated,
        route_from_text=route_from_text,
        route_changes=derive_route_changes(points),
        estimated_elapsed_times=elapsed_times,
        extensions=extensions,
        warnings=warnings,
        raw_fields=raw_fields,
    )
