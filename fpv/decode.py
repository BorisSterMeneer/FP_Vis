"""Step 6: readable summary and decoded fields of a FlightModel for the side panel.

Labels, item ids and the FIXM counterpart of every field come from fpv/mapping.py (which equals
docs/ats_fixm_mapping.md). This module adds the decode tables (what a code means) as data and the logic that
shows, per mapping row, the raw value as written in the file and the plain-language meaning.

The meaning is decoded from the normalised FlightModel, so the same flight gives the same text for FPL2012
and FIXM; the raw value differs: for FPL2012 the text of the item, for FIXM the elements (path = value).
Every raw field of the model ends up in exactly one row ("Other FIXM fields" for core fields without a row).
"""
import re
from typing import Any, Callable, Optional

from . import mapping
from .geo import FT_M, KT_MPS
from .mapping import FIXM_ONLY, FieldMapping
from .model import FlightModel, point_label
from .route import tokenize_route

# ---------------------------------------------------------------- decode tables (data)

FLIGHT_RULES = {"I": "IFR", "V": "VFR", "Y": "IFR first, then VFR (change on the route)",
                "Z": "VFR first, then IFR (change on the route)"}
FLIGHT_TYPE = {"S": "Scheduled air service", "N": "Non-scheduled air transport operation", "G": "General aviation",
               "M": "Military", "X": "Other"}
WAKE = {"L": "Light (max take-off mass 7 000 kg or less)", "M": "Medium (more than 7 000 kg, less than 136 000 kg)",
        "H": "Heavy (136 000 kg or more)", "J": "Super (e.g. A380)"}
APPROACH_CATEGORY = {"A": "Category A (Vat below 91 kt)", "B": "Category B (Vat 91-120 kt)",
                     "C": "Category C (Vat 121-140 kt)", "D": "Category D (Vat 141-165 kt)",
                     "E": "Category E (Vat 166-210 kt)", "H": "Helicopter"}

EQUIPMENT = {   # Item 10a
    "N": "No COM/NAV/approach aid equipment for the route, or it is unserviceable",
    "S": "Standard equipment (VHF RTF, VOR and ILS unless the ATS authority prescribes another combination)",
    "A": "GBAS landing system", "B": "LPV (APV with SBAS)", "C": "LORAN C", "D": "DME",
    "E1": "FMC waypoint position reporting (ACARS)", "E2": "D-FIS via ACARS", "E3": "Pre-departure clearance via ACARS",
    "F": "ADF", "G": "GNSS", "H": "HF RTF", "I": "Inertial navigation",
    "J1": "CPDLC ATN VDL Mode 2", "J2": "CPDLC FANS 1/A HFDL", "J3": "CPDLC FANS 1/A VDL Mode A",
    "J4": "CPDLC FANS 1/A VDL Mode 2", "J5": "CPDLC FANS 1/A SATCOM (Inmarsat)",
    "J6": "CPDLC FANS 1/A SATCOM (MTSAT)", "J7": "CPDLC FANS 1/A SATCOM (Iridium)",
    "K": "MLS", "L": "ILS", "M1": "ATC SATVOICE (Inmarsat)", "M2": "ATC SATVOICE (MTSAT)",
    "M3": "ATC SATVOICE (Iridium)", "O": "VOR", "P1": "CPDLC RCP 400", "P2": "CPDLC RCP 240",
    "P3": "SATVOICE RCP 400", "P4": "Reserved for RCP", "P5": "Reserved for RCP", "P6": "Reserved for RCP",
    "P7": "Reserved for RCP", "P8": "Reserved for RCP", "P9": "Reserved for RCP",
    "R": "PBN approved (see PBN/ in Item 18)", "T": "TACAN", "U": "UHF RTF", "V": "VHF RTF",
    "W": "RVSM approved", "X": "MNPS / NAT HLA approved", "Y": "VHF with 8.33 kHz channel spacing",
    "Z": "Other equipment carried (see COM/, NAV/, DAT/ in Item 18)",
}
SURVEILLANCE = {   # Item 10b
    "N": "No surveillance equipment", "A": "Transponder Mode A (4 digits, 4096 codes)",
    "C": "Transponder Mode A and Mode C", "E": "Mode S with aircraft identification, pressure altitude and ADS-B (extended squitter)",
    "H": "Mode S with aircraft identification, pressure altitude and enhanced surveillance",
    "I": "Mode S with aircraft identification, no pressure altitude",
    "L": "Mode S with aircraft identification, pressure altitude, ADS-B and enhanced surveillance",
    "P": "Mode S with pressure altitude, no aircraft identification",
    "S": "Mode S with pressure altitude and aircraft identification",
    "X": "Mode S with neither aircraft identification nor pressure altitude",
    "B1": "ADS-B 1090 MHz, out only", "B2": "ADS-B 1090 MHz, out and in",
    "U1": "ADS-B UAT, out only", "U2": "ADS-B UAT, out and in",
    "V1": "ADS-B VDL Mode 4, out only", "V2": "ADS-B VDL Mode 4, out and in",
    "D1": "ADS-C with FANS 1/A", "G1": "ADS-C with ATN",
}
PBN = {   # Item 18 PBN/
    "A1": "RNAV 10 (RNP 10)", "B1": "RNAV 5, all permitted sensors", "B2": "RNAV 5, GNSS",
    "B3": "RNAV 5, DME/DME", "B4": "RNAV 5, VOR/DME", "B5": "RNAV 5, INS or IRS", "B6": "RNAV 5, LORAN C",
    "C1": "RNAV 2, all permitted sensors", "C2": "RNAV 2, GNSS", "C3": "RNAV 2, DME/DME", "C4": "RNAV 2, DME/DME/IRU",
    "D1": "RNAV 1, all permitted sensors", "D2": "RNAV 1, GNSS", "D3": "RNAV 1, DME/DME", "D4": "RNAV 1, DME/DME/IRU",
    "L1": "RNP 4", "O1": "Basic RNP 1, all permitted sensors", "O2": "Basic RNP 1, GNSS",
    "O3": "Basic RNP 1, DME/DME", "O4": "Basic RNP 1, DME/DME/IRU", "S1": "RNP APCH",
    "S2": "RNP APCH with BARO-VNAV", "T1": "RNP AR APCH with RF (special authorisation)",
    "T2": "RNP AR APCH without RF (special authorisation)",
}
SPECIAL_HANDLING = {   # Item 18 STS/
    "ALTRV": "Flight operated in accordance with an altitude reservation", "ATFMX": "Exempted from ATFM measures",
    "FFR": "Fire-fighting", "FLTCK": "Flight check for calibration of navaids", "HAZMAT": "Flight carrying hazardous material",
    "HEAD": "Flight with Head of State status", "HOSP": "Medical flight declared by medical authorities",
    "HUM": "Flight operating on a humanitarian mission", "MARSA": "Military entity assumes responsibility for separation",
    "MEDEVAC": "Life-critical medical emergency evacuation", "NONRVSM": "Non-RVSM capable flight intending to operate in RVSM airspace",
    "SAR": "Search and rescue mission", "STATE": "Flight engaged in military, customs or police services",
}
SPEED_UNIT = {"N": "knots (true airspeed)", "K": "km/h (true airspeed)", "M": "Mach number (hundredths)"}
LEVEL_UNIT = {"F": "flight level (hundreds of feet)", "A": "altitude (hundreds of feet)",
              "S": "standard metric level (tens of metres)", "M": "metric altitude (tens of metres)"}
AERODROME_SPECIAL = {"ZZZZ": "no ICAO location indicator: the name/position is given in Item 18",
                     "AFIL": "flight plan filed in the air (position in Item 18)"}

ITEM18_NAMES = {
    "STS": "Special handling", "PBN": "Performance-based navigation", "NAV": "Other navigation capabilities",
    "COM": "Other communication capabilities", "DAT": "Other datalink capabilities",
    "SUR": "Other surveillance capabilities", "DEP": "Departure aerodrome (name/position)",
    "DEST": "Destination aerodrome (name/position)", "DOF": "Date of flight", "REG": "Registration",
    "EET": "Estimated elapsed times", "SEL": "SELCAL code", "TYP": "Aircraft type(s) when Item 9 is ZZZZ",
    "CODE": "Aircraft address (Mode S, 24-bit)", "DLE": "En-route delay", "OPR": "Operator",
    "ORGN": "Originator", "PER": "Aircraft performance (approach category)", "ALTN": "Alternate aerodrome(s) (name/position)",
    "RALT": "En-route alternate aerodrome(s)", "TALT": "Take-off alternate aerodrome", "RIF": "Re-clearance in flight",
    "RMK": "Remarks",
}
ITEM18_TEXT = {   # meaning of keys whose value is shown as written
    "TYP": "Type designator(s) of the aircraft when Item 9 says ZZZZ.",
    "DLE": "Significant point followed by the planned delay (HHMM).",
    "RALT": "ICAO indicators or names of en-route alternate aerodromes.",
    "TALT": "Take-off alternate aerodrome.",
    "RIF": "Route to a revised destination aerodrome, followed by its indicator.",
}
ITEM19 = {   # letter -> (mapping item id, name)
    "E": ("19a", "Endurance (HHMM)"), "P": ("19b", "Persons on board"), "R": ("19c", "Emergency radio (U UHF, V VHF, E ELT)"),
    "S": ("19d", "Survival equipment (P polar, D desert, M maritime, J jungle)"),
    "J": ("19e", "Jackets (L light, F fluorescein, U UHF, V VHF)"), "D": ("19f", "Dinghies (number, capacity, cover, colour)"),
    "A": ("19g", "Aircraft colour and markings"), "N": ("19h", "Remarks"), "C": ("19i", "Pilot in command"),
}
ITEM19_KEYS = {item: letter for letter, (item, _) in ITEM19.items()}

# FIXM paths that are not written in the mapping table but are needed to assign every element to one row
# (relative fragments of the document such as `referencePoint`, and the FIXM-only content).
EXTRA_FIXM_PATHS: dict[tuple[str, str], tuple[str, ...]] = {
    ("item18", "DEP"): ("departure/departureAerodrome",),
    ("item18", "DEST"): ("arrival/destinationAerodrome",),
    ("item18", "ALTN"): ("arrival/destinationAerodromeAlternate",),
    ("items7-16", "15c3/4"): ("element/routeChange",),
    ("items7-16", "15c6"): ("element/routeChange/cruiseClimbStart",),
}
# paths a row only refers to (the point a delay or a cruise climb is attached to); 15c3/4 owns them
IGNORED_FIXM_PATHS: dict[tuple[str, str], tuple[str, ...]] = {
    ("item18", "DLE"): ("routeTrajectoryGroup/<kind>/element/elementStartPoint",),
    ("items7-16", "15c6"): ("element/elementStartPoint",),
}
FIXM_ONLY_PATHS = {
    "GUFI": ("flightIdentification/gufi",),
    "IATA flight designator": ("flightIdentification/iataFlightDesignator",),
    "takeoffMass": ("takeoffMass",),
    "4D trajectory (position/altitude/time/met per point)": ("element/point4D",),
    "TOP_OF_CLIMB / TOP_OF_DESCENT": ("element/point4D/pointProperty",),
    "alongRouteDistance": ("element/alongRouteDistance",),
}

LABELS = {   # panel strings, in one place (easy to translate later)
    "flight": "Flight", "operator": "Operator", "aircraft": "Aircraft", "rules": "Flight rules / type",
    "route": "Route", "path": "Path", "eobt": "EOBT", "eet": "Filed total EET", "cruise": "Cruise",
    "alternates": "Alternates", "equipment": "Equipment", "remarks": "Remarks", "format": "Format",
    "unknown": "unknown", "none": "none", "warnings": "Warnings",
    "sec_items7-16": "Items 7-16", "sec_item18": "Item 18 (other information)", "sec_item19": "Item 19 (supplementary)",
    "sec_fixm_only": "FIXM only (no FPL2012 counterpart)", "sec_other": "Other FIXM fields (not in the ATS mapping)",
}
_SECTIONS = ("items7-16", "item18", "item19")
_MAX_RAW_LINES = 12


# ---------------------------------------------------------------- formatting helpers

def _codes(codes: list[str], table: dict[str, str]) -> list[str]:
    return [f"{code} - {table.get(code, 'code not in the decode table')}" for code in codes]


def _length(metres: float) -> str:
    feet = metres / FT_M
    return f"FL{round(feet / 100):03d} ({round(feet)} ft, {round(metres)} m)"


def _speed(speed_mps: Optional[float], mach: Optional[float]) -> Optional[str]:
    if mach is not None:
        return f"Mach {mach:.2f}"
    if speed_mps is not None:
        return f"{round(speed_mps / KT_MPS)} kt true airspeed ({round(speed_mps * 3.6)} km/h)"
    return None


def _hhmm(seconds: Optional[float]) -> Optional[str]:
    if seconds is None:
        return None
    return f"{int(seconds) // 3600}:{int(seconds) % 3600 // 60:02d} h"


def _datetime(value) -> Optional[str]:
    return value.strftime("%Y-%m-%d %H:%M UTC") if value is not None else None


def _aerodrome(code: Optional[str], name: Optional[str], lat: Optional[float], lon: Optional[float]) -> list[str]:
    if not code:
        return []
    line = code if code not in AERODROME_SPECIAL else f"{code} - {AERODROME_SPECIAL[code]}"
    if name:
        line += f"; name: {name}"
    if lat is not None and lon is not None:
        line += f"; position {lat:.4f}, {lon:.4f}"
    return [line]


def _change_text(change: dict[str, Any]) -> str:
    parts = []
    speed = _speed(change.get("speed_mps"), change.get("speed_mach"))
    if speed:
        parts.append(speed)
    if change.get("level_m") is not None:
        parts.append(_length(change["level_m"]))
    if change.get("rules"):
        parts.append(change["rules"])
    return ", ".join(parts)


def _designators(model: FlightModel, kind: str) -> list[str]:
    """SID / STAR / AIRWAY designators in route order: from the Item 15 text (FPL2012, route text only), else from the
    segments of the points (FIXM elements)."""
    if model.source_format != "FPL2012" and not model.route_from_text:
        return _segments(model, kind)
    tokens = tokenize_route(model.route_text or "", require_initial=False).tokens
    if kind == "AIRWAY":
        return list(dict.fromkeys(t.text for t in tokens if t.kind == "airway"))
    if kind == "SID":
        return [tokens[0].text] if tokens and tokens[0].kind == "procedure" else []
    last = [t for t in tokens if t.kind not in ("dct", "truncation")][-1:]
    return [last[0].text] if last and last[0].kind == "procedure" and len(tokens) > 1 else []


def _segments(model: FlightModel, kind: str) -> list[str]:
    """Designators of SID / STAR / AIRWAY segments in route order, without repeats."""
    seen: list[str] = []
    for point in model.points:
        segment = point.segment_to_next
        if segment.get("type") == kind and segment.get("designator") and segment["designator"] not in seen:
            seen.append(segment["designator"])
    return seen


def _route_summary(model: FlightModel) -> str:
    if model.route_text:
        return model.route_text
    names = [p.name or point_label(p) for p in model.points if p.filed and p.role == "enroute" and p.name]
    return " ".join(names)


# ---------------------------------------------------------------- meaning per mapping row (from the model)

def _meaning_rules(model): return [f"{model.flight_rules} - {FLIGHT_RULES.get(model.flight_rules, '?')}"] if model.flight_rules else []
def _meaning_type(model): return [f"{model.flight_type} - {FLIGHT_TYPE.get(model.flight_type, '?')}"] if model.flight_type else []
def _meaning_wake(model): return [f"{model.aircraft.wake_category} - {WAKE.get(model.aircraft.wake_category, '?')}"] if model.aircraft.wake_category else []


def _meaning_9b(model):
    if not model.aircraft.type:
        return []
    note = " (type not listed: see TYP/ in Item 18)" if model.aircraft.type == "ZZZZ" else ""
    return [f"{model.aircraft.type}{note}"]


def _meaning_10a(model):
    caps = model.capabilities
    lines = ["S - " + EQUIPMENT["S"]] if caps.standard else []
    return lines + _codes(caps.comm, EQUIPMENT) + _codes(caps.datalink, EQUIPMENT) + _codes(caps.nav, EQUIPMENT)


def _meaning_cruise_speed(model):
    return [text] if (text := _speed(model.cruise.speed_mps, model.cruise.speed_mach)) else []


def _meaning_cruise_level(model):
    if model.cruise.level_m is not None:
        return [_length(model.cruise.level_m)]
    return ["VFR: no cruising level"] if model.cruise.level_raw == "VFR" else []


def _meaning_route(model):
    if not model.points and not model.route_text:
        return []
    route_points = [p for p in model.points if p.source != "estimated"]
    filed = [p for p in route_points if p.filed and p.role == "enroute"]
    unresolved = [p.name for p in model.points if not p.resolved and p.name]
    lines = [f"{len(route_points)} route points, {len(filed)} written as en-route significant points"
             + (" (route built from the route text)" if model.route_from_text else "")]
    if model.truncated:
        lines.append("Route truncated: the route stops before the destination")
    if unresolved:
        lines.append("Not resolved (no position): " + ", ".join(unresolved))
    return lines


def _meaning_significant(model):
    lines = [f"{p.name}" + (f" - from here on: {_change_text(p.change)}" if p.change and _change_text(p.change) else "")
             for p in model.points if p.filed and p.role == "enroute" and p.name]
    return lines


def _meaning_changes(key: str, text: str) -> Callable:
    def meaning(model):
        return [f"At {c['at'] or '(unnamed point)'}: {text(c)}" for c in model.route_changes if key in c]
    return meaning


def _climb_text(change: dict[str, Any]) -> str:
    climb = change["cruise_climb"]
    parts = [_speed(climb.get("speed_mps"), climb.get("speed_mach"))]
    if "lower_level_m" in climb:
        parts.append("from " + _length(climb["lower_level_m"]))
    if "upper_level_m" in climb:
        parts.append("to " + _length(climb["upper_level_m"]))
    elif climb.get("upper_at_or_above"):
        parts.append("and above")
    return "cruise climb " + ", ".join(p for p in parts if p) + " (not drawn)"


def _meaning_destination(model):
    d = model.destination
    return _aerodrome(d.aerodrome, d.name, d.lat, d.lon)


def _meaning_alternates(model):
    return [line for info in model.destination.alternates_info
            for line in _aerodrome(info["aerodrome"], info.get("name"), info.get("lat"), info.get("lon"))] \
        or list(model.destination.alternates)


def _meaning_eet_list(model):
    place = {"region": "FIR/region", "point": "point", "longitude": "longitude"}
    return [f"{place.get(e['location_type'], e['location_type'])} {e['location']}: {_hhmm(e['elapsed_s'])} after take-off"
            for e in model.estimated_elapsed_times]


def _meaning_dep(model):
    d = model.departure
    return _aerodrome(d.aerodrome, d.name, d.lat, d.lon) if d.aerodrome in AERODROME_SPECIAL else []


def _meaning_dest(model):
    d = model.destination
    return _aerodrome(d.aerodrome, d.name, d.lat, d.lon) if d.aerodrome in AERODROME_SPECIAL else []


def _meaning_pbn(model):
    return _codes(model.capabilities.pbn, PBN)


def _meaning_other(text: Optional[str], what: str) -> list[str]:
    return [f"{what}: {text}"] if text else []


def _meaning_sts(model):
    return _codes(model.capabilities.special_handling, SPECIAL_HANDLING)


def _meaning_per(model):
    category = model.aircraft.approach_category
    return [f"{category} - {APPROACH_CATEGORY.get(category, '?')}"] if category else []


def _meaning_dof(model):
    eobt = model.departure.eobt
    return [f"{eobt:%Y-%m-%d}"] if eobt is not None else []


def _meaning_ssr(model):
    code = model.identification.ssr_code
    return [f"Mode A code {code}"] if code else []


def _meaning_count(model):
    count = model.aircraft.count
    return [str(count) if count else "1 (not stated)"] if model.aircraft.type else []


def _meaning_flat(*paths: str) -> Callable:
    """Dotted FlightModel attribute(s) shown as text."""
    def meaning(model):
        values = []
        for path in paths:
            value = model
            for part in path.split("."):
                value = getattr(value, part, None)
            if value not in (None, [], {}):
                values.append(", ".join(value) if isinstance(value, list) else str(value))
        return values
    return meaning


_MEANING: dict[tuple[str, str], Callable[[FlightModel], list[str]]] = {
    ("7a", "Aircraft identification"): _meaning_flat("identification.callsign"),
    ("7b/c", "SSR mode and code"): _meaning_ssr,
    ("8a", "Flight rules"): _meaning_rules,
    ("8b", "Type of flight"): _meaning_type,
    ("9a", "Number of aircraft"): _meaning_count,
    ("9b", "Aircraft type"): _meaning_9b,
    ("9c", "Wake category"): _meaning_wake,
    ("10a", "Equipment"): _meaning_10a,
    ("10b", "Surveillance"): lambda model: _codes(model.capabilities.surveillance, SURVEILLANCE),
    ("13a", "Departure aerodrome"): lambda m: _aerodrome(m.departure.aerodrome, m.departure.name, m.departure.lat, m.departure.lon),
    ("13b", "EOBT"): lambda m: [_datetime(m.departure.eobt)] if m.departure.eobt else [],
    ("15a", "Cruising speed"): _meaning_cruise_speed,
    ("15b", "Cruising level"): _meaning_cruise_level,
    ("15c", "Route"): _meaning_route,
    ("15c1", "SID"): lambda m: [f"{d} (procedure not expanded)" for d in _designators(m, "SID")],
    ("15c2", "ATS route (airway)"): lambda m: _designators(m, "AIRWAY"),
    ("15c3/4", "Significant point (incl. speed/level change point)"): _meaning_significant,
    ("15c5", "VFR/IFR change"): _meaning_changes("rules", lambda c: f"change to {c['rules']}"),
    ("15c5", "DCT"): lambda m: [f"{n} direct segment(s)"] if (n := sum(
        p.filed and p.segment_to_next.get("type") == "DCT" for p in m.points)) else [],
    ("15c5", "Truncation `T`"): lambda m: ["Route truncated"] if m.truncated else [],
    ("15c6", "Cruise climb"): _meaning_changes("cruise_climb", _climb_text),
    ("15c7", "STAR"): lambda m: [f"{d} (procedure not expanded)" for d in _designators(m, "STAR")],
    ("16a", "Destination"): _meaning_destination,
    ("16b", "Total EET"): lambda m: [_hhmm(m.total_eet_s)] if m.total_eet_s is not None else [],
    ("16c", "Alternates"): _meaning_alternates,
    ("item18", "STS"): _meaning_sts,
    ("item18", "PBN"): _meaning_pbn,
    ("item18", "NAV"): lambda m: _meaning_other(m.capabilities.other_nav, "Other navigation capabilities"),
    ("item18", "COM"): lambda m: _meaning_other(m.capabilities.other_comm, "Other communication capabilities"),
    ("item18", "DAT"): lambda m: _meaning_other(m.capabilities.other_datalink, "Other datalink capabilities"),
    ("item18", "SUR"): lambda m: _meaning_other(m.capabilities.other_surveillance, "Other surveillance capabilities"),
    ("item18", "DEP"): _meaning_dep,
    ("item18", "DEST"): _meaning_dest,
    ("item18", "DOF"): _meaning_dof,
    ("item18", "REG"): _meaning_flat("identification.registration"),
    ("item18", "EET"): _meaning_eet_list,
    ("item18", "SEL"): _meaning_flat("capabilities.selcal"),
    ("item18", "CODE"): lambda m: [f"Mode S address {m.identification.aircraft_address}"] if m.identification.aircraft_address else [],
    ("item18", "OPR"): _meaning_flat("identification.operator"),
    ("item18", "ORGN"): _meaning_flat("identification.originator"),
    ("item18", "PER"): _meaning_per,
    ("item18", "ALTN"): lambda m: _meaning_alternates(m) if any(i.get("name") for i in m.destination.alternates_info) else [],
    ("item18", "RMK"): _meaning_flat("remarks"),
}


# ---------------------------------------------------------------- raw values

def _split_item(model: FlightModel, row: FieldMapping) -> Optional[str]:
    """The part of the FPL2012 item text that belongs to a row of items 7-16 (None: not in this file)."""
    entry = model.raw_fields.get(row.fpl_raw_key)
    text = entry["value"] if entry else None
    if row.section == "item18":
        return text
    item = row.item
    if row.item == "7b/c":
        ssr = model.raw_fields.get("item7/ssr")
        return ssr["value"] if ssr else None
    if text is None:
        return None
    patterns = {
        "7a": r"([^/]+)", "8a": r"(.)", "8b": r".(.)", "9a": r"(\d*)[A-Z]", "9b": r"\d*([A-Z][A-Z0-9]{1,3})/",
        "9c": r".*/(.)", "10a": r"([^/]+)/", "10b": r"[^/]+/(.+)", "13a": r"(.{4})", "13b": r".{4}(.+)",
        "15a": r"([NKM]\d{3,4})", "15b": r"[NKM]\d{3,4}(F\d{3}|A\d{3}|S\d{4}|M\d{4}|VFR)",
        "16a": r"(.{4})", "16b": r".{4}(\d{4})", "16c": r".{8} (.+)",
    }
    if item in patterns:
        match = re.match(patterns[item], text)
        return match[1] if match and match[1] else None
    words = text.split()
    if item == "15c":
        rest = text.split(" ", 1)[1] if " " in text else ""
        return rest or None
    if item == "15c1":
        return " ".join(_designators(model, "SID")) or None
    if item == "15c2":
        return " ".join(_designators(model, "AIRWAY")) or None
    if item == "15c7":
        return " ".join(_designators(model, "STAR")) or None
    if item == "15c3/4":
        names = [w for w in words[1:]
                 if w not in ("DCT", "VFR", "IFR", "T") and ("/" in w or re.fullmatch(r"[A-Z]{2,5}|\d{2,4}[NS]\d{3,5}[EW]", w))]
        return " ".join(names) or None
    if row.content == "VFR/IFR change":
        return " ".join(w for w in words if w in ("VFR", "IFR")) or None
    if row.content == "DCT":
        return " ".join(w for w in words if w == "DCT") or None
    if row.content.startswith("Truncation"):
        return "T" if "T" in words else None
    if item == "15c6":
        return " ".join(w for w in words if w.startswith("C/")) or None
    return None


def _item19(model: FlightModel) -> dict[str, str]:
    text = (model.raw_fields.get("item19") or {}).get("value", "")
    parts = re.split(r"(?:(?<=\s)|^)([EPRSJDANC])/", text)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def _path_matches(key: str, path: str) -> Optional[int]:
    """Depth in key where `path` ends if it matches as a run of whole segments, else None."""
    key_parts, path_parts = key.split("/"), path.split("/")
    for start in range(len(key_parts) - len(path_parts) + 1):
        if key_parts[start:start + len(path_parts)] == path_parts:
            return start + len(path_parts)
    return None


def _normalise_key(key: str) -> str:
    key = re.sub(r"\[\d+\]", "", key)
    return re.sub(r"^routeTrajectoryGroup/[^/]+/", "routeTrajectoryGroup/<kind>/", key)


def _row_paths(row: FieldMapping) -> list[str]:
    """FIXM paths of a row as keys can match them. The first path of the document text is always a path; later
    single names (`referencePoint`, `lowerLevel`) are fragments relative to an earlier path and are skipped."""
    paths = [p for i, p in enumerate(row.fixm_paths)
             if re.fullmatch(r"[a-z][A-Za-z0-9]*(?:/[A-Za-z0-9<>]+)*", p) and (i == 0 or "/" in p)]
    paths = [p for p in paths if p not in IGNORED_FIXM_PATHS.get((row.section, row.item), ())]
    return paths + list(EXTRA_FIXM_PATHS.get((row.section, row.item), ()))


def _owner(row: FieldMapping) -> str:
    return f"{row.section}|{row.item}|{row.content}"


def _meaning_key(row: FieldMapping) -> tuple[str, str]:
    return ("item18", row.item) if row.section == "item18" else (row.item, row.content)


def _assign_fixm_keys(model: FlightModel) -> dict[Optional[str], list[str]]:
    """Assign every raw FIXM key to the row (or FIXM-only name) with the deepest matching path; rest -> None."""
    candidates = [(_owner(row), path) for row in mapping.FIELD_MAPPINGS for path in _row_paths(row)]
    candidates += [(name, path) for name, paths in FIXM_ONLY_PATHS.items() for path in paths]
    assigned: dict[Optional[str], list[str]] = {}
    for key in model.raw_fields:
        normal = _normalise_key(key)
        best: Optional[tuple[str, str]] = None
        best_depth = -1
        for owner, path in candidates:
            depth = _path_matches(normal, path)
            if depth is not None and (depth > best_depth or (depth == best_depth and len(path) > len(best[1]))):
                best, best_depth = (owner, path), depth
        assigned.setdefault(best[0] if best else None, []).append(key)
    return assigned


# ---------------------------------------------------------------- panel

def _raw_lines_fixm(model: FlightModel, keys: list[str]) -> tuple[list[dict[str, str]], int]:
    lines = []
    for key in keys:
        entry = model.raw_fields[key]
        value = entry["value"] + (f" {entry['uom']}" if entry.get("uom") else "")
        lines.append({"path": key, "text": value})
    return lines[:_MAX_RAW_LINES], max(0, len(lines) - _MAX_RAW_LINES)


def _help(row: FieldMapping) -> str:
    if row.section == "item18":
        return ITEM18_TEXT.get(row.item, "")
    if row.section == "item19":
        return ITEM19[ITEM19_KEYS[row.item]][1]
    return ""


def _row(row: FieldMapping, model: FlightModel, raw: list[dict[str, str]], more: int) -> dict[str, Any]:
    meaning = [] if row.section == "item19" else [m for m in _MEANING.get(_meaning_key(row), lambda _m: [])(model) if m]
    return {
        "item": row.item,
        "label": row.content or ITEM18_NAMES.get(row.item, row.item),
        "help": _help(row),
        "raw": raw,
        "raw_more": more,
        "meaning": meaning,
        "warnings": model.capabilities.consistency_warnings() if row.section == "item18" and row.item == "PBN" else [],
        "fpl_item": f"Item 18 {row.item}/" if row.section == "item18" else f"Item {row.item}",
        "fixm_path": row.fixm,
        "present": bool(raw) or bool(meaning),
    }


def build_decoded(model: FlightModel) -> list[dict[str, Any]]:
    """Groups of rows in the order of the ATS message; see the module docstring."""
    fixm = model.source_format == "FIXM"
    assigned = _assign_fixm_keys(model) if fixm else {}
    item19 = {} if fixm else _item19(model)
    groups: list[dict[str, Any]] = []
    mapped_rows: dict[str, dict[str, Any]] = {}
    for section in _SECTIONS:
        rows = []
        for row in mapping.mappings_for(section):
            more = 0
            if fixm:
                raw, more = _raw_lines_fixm(model, assigned.get(_owner(row), []))
            else:
                value = item19.get(ITEM19_KEYS.get(row.item, "")) if section == "item19" else _split_item(model, row)
                raw = [{"text": value}] if value else []
            decoded_row = _row(row, model, raw, more)
            rows.append(decoded_row)
            mapped_rows[_owner(row)] = decoded_row
        groups.append({"id": section, "title": LABELS[f"sec_{section}"], "rows": rows})

    only_rows = []
    for name, _fields in FIXM_ONLY:
        raw, more = _raw_lines_fixm(model, assigned.get(name, [])) if fixm else ([], 0)
        only_rows.append({"item": "", "label": name, "help": "", "raw": raw, "raw_more": more, "meaning": [],
                          "fpl_item": "", "fixm_path": ", ".join(FIXM_ONLY_PATHS.get(name, ())), "present": bool(raw)})
    groups.append({"id": "fixm_only", "title": LABELS["sec_fixm_only"], "rows": only_rows})
    if assigned.get(None):
        other_rows = []
        for key in assigned[None]:
            raw, _ = _raw_lines_fixm(model, [key])
            other_rows.append({"item": "", "label": key, "help": "", "raw": [{"text": raw[0]["text"]}], "raw_more": 0,
                               "meaning": [], "fpl_item": "", "fixm_path": key, "present": True})
        groups.append({"id": "other", "title": LABELS["sec_other"], "rows": other_rows})
    hook_rows: dict[str, dict[str, Any]] = {}
    for extension in model.extensions:
        hook = extension["path"].removeprefix("flight/")
        if hook not in hook_rows:
            normal_hook = _normalise_key(hook)
            candidates = [
                (abs(len(path.split("/")) - len(normal_hook.split("/"))), mapped)
                for mapped in mapping.FIELD_MAPPINGS for path in _row_paths(mapped)
                if path == normal_hook or path.startswith(normal_hook + "/") or normal_hook.startswith(path + "/")
            ]
            row = {"item": "", "label": f"Core: {hook}", "help": "", "raw": [], "raw_more": 0,
                   "meaning": [], "fpl_item": "", "fixm_path": hook, "present": False, "extensions": []}
            if candidates:
                mapped = min(candidates, key=lambda candidate: candidate[0])[1]
                group = next(group for group in groups if group["id"] == mapped.section)
                index = group["rows"].index(mapped_rows[_owner(mapped)])
                group["rows"].insert(index, row)
            else:
                group = next((group for group in groups if group["id"] == "other"), None)
                if group is None:
                    group = {"id": "other", "title": LABELS["sec_other"], "rows": []}
                    groups.append(group)
                group["rows"].append(row)
            hook_rows[hook] = row
        hook_rows[hook]["extensions"].append(extension)
    return groups


def build_summary(model: FlightModel) -> list[dict[str, str]]:
    ident, dep, dest, cruise, ac = model.identification, model.departure, model.destination, model.cruise, model.aircraft
    name = ident.callsign or LABELS["unknown"]
    extra = ", ".join(x for x in (ident.iata_designator, ident.registration) if x)
    wake = WAKE.get(ac.wake_category, "").split(" (")[0].lower()
    aircraft = " ".join(filter(None, [f"{ac.count} x" if ac.count else None, ac.type,
                                      f"({wake} wake turbulence)" if wake else None]))

    def place(code: Optional[str], place_name: Optional[str]) -> str:
        return f"{code} ({place_name})" if code and place_name else (code or LABELS["unknown"])

    cruise_parts = [p for p in (_speed(cruise.speed_mps, cruise.speed_mach),
                                _length(cruise.level_m) if cruise.level_m is not None else None) if p]
    caps = model.capabilities
    equipment = []
    if caps.pbn:
        equipment.append("PBN " + ", ".join(PBN.get(c, c).split(",")[0] for c in caps.pbn))
    if caps.surveillance:
        equipment.append("surveillance " + " ".join(caps.surveillance))
    rows = [
        (LABELS["flight"], f"{name} ({extra})" if extra else name),
        (LABELS["operator"], ident.operator),
        (LABELS["aircraft"], aircraft),
        (LABELS["rules"], ", ".join(x for x in (FLIGHT_RULES.get(model.flight_rules), FLIGHT_TYPE.get(model.flight_type)) if x)),
        (LABELS["route"], f"{place(dep.aerodrome, dep.name)} to {place(dest.aerodrome, dest.name)}"),
        (LABELS["path"], _route_summary(model)),
        (LABELS["eobt"], _datetime(dep.eobt)),
        (LABELS["cruise"], ", ".join(cruise_parts)),
        (LABELS["eet"], _hhmm(model.total_eet_s)),
        (LABELS["alternates"], "; ".join(
            " ".join(filter(None, [info["aerodrome"], f"({info['name']})" if info.get("name") else None]))
            for info in dest.alternates_info) or LABELS["none"]),
        (LABELS["equipment"], "; ".join(equipment)),
        (LABELS["remarks"], model.remarks),
        (LABELS["warnings"], str(len(model.warnings)) if model.warnings else LABELS["none"]),
    ]
    return [{"label": label, "value": value} for label, value in rows if value]


def build_panel(model: FlightModel) -> dict[str, Any]:
    return {"summary": build_summary(model), "decoded": build_decoded(model)}
