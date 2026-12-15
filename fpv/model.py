from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Optional


@dataclass
class Identification:
    callsign: Optional[str] = None
    operator: Optional[str] = None
    iata_designator: Optional[str] = None
    gufi: Optional[str] = None
    registration: Optional[str] = None
    aircraft_address: Optional[str] = None
    ssr_code: Optional[str] = None      # 4-digit Mode A code (FPL2012 item 7b/c without the mode letter)
    originator: Optional[str] = None    # FIXM flightPlanOriginator/name, FPL2012 ORGN/ (not the AFTN linkage)


@dataclass
class Aircraft:
    type: Optional[str] = None
    count: Optional[int] = None
    wake_category: Optional[str] = None
    approach_category: Optional[str] = None


def sorted_codes(codes) -> list[str]:
    """Capability codes are a set: both parsers store them sorted and without duplicates so models compare equal."""
    return sorted(set(codes))


@dataclass
class Capabilities:
    """Filled identically by both parsers (see docs/ats_fixm_mapping.md, Items 10 and 18)."""
    comm: list[str] = field(default_factory=list)          # Item 10a radio codes / FIXM communicationCapabilityCode
    datalink: list[str] = field(default_factory=list)      # Item 10a J1-J7 / FIXM datalinkCommunicationCapabilityCode
    nav: list[str] = field(default_factory=list)           # Item 10a nav codes / FIXM navigationCapabilityCode
    pbn: list[str] = field(default_factory=list)           # Item 18 PBN/ / FIXM performanceBasedCode
    surveillance: list[str] = field(default_factory=list)  # Item 10b / FIXM surveillanceCapabilityCode
    standard: bool = False                                 # Item 10a "S" / FIXM standardCapabilities
    other_comm: Optional[str] = None                       # COM/ / otherCommunicationCapabilities
    other_datalink: Optional[str] = None                   # DAT/ / otherDatalinkCapabilities
    other_nav: Optional[str] = None                        # NAV/ / otherNavigationCapabilities
    other_surveillance: Optional[str] = None               # SUR/ / otherSurveillanceCapabilities
    special_handling: list[str] = field(default_factory=list)  # STS/ / specialHandling (order as filed)
    selcal: Optional[str] = None                           # SEL/ / selectiveCallingCode
    # only content without a mapping to the other format: {path: value} (FIXM: e.g. survival/..., Item 19 not parsed)
    other: dict[str, Any] = field(default_factory=dict)

    def consistency_warnings(self) -> list[str]:
        if self.pbn and "R" not in self.nav:
            return ["PBN/ filed without R in item 10a"]
        return []


@dataclass
class Departure:
    aerodrome: Optional[str] = None
    eobt: Optional[datetime] = None
    name: Optional[str] = None      # free-text name from Item 18 DEP/ (e.g. for ZZZZ)
    lat: Optional[float] = None
    lon: Optional[float] = None
    elev_m: Optional[float] = None


@dataclass
class Destination:
    aerodrome: Optional[str] = None
    alternates: list[str] = field(default_factory=list)
    name: Optional[str] = None      # free-text name from Item 18 DEST/
    lat: Optional[float] = None
    lon: Optional[float] = None
    elev_m: Optional[float] = None
    # one entry per alternate: {aerodrome, name, lat, lon}
    alternates_info: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Cruise:
    speed_mps: Optional[float] = None
    speed_mach: Optional[float] = None    # kept as Mach, no TAS conversion here
    speed_raw: Optional[str] = None
    level_m: Optional[float] = None
    level_raw: Optional[str] = None


@dataclass
class RoutePoint:
    name: Optional[str] = None
    kind: Literal["airport", "fix", "navaid", "coordinate", "trajectory_point"] = "trajectory_point"
    lat: Optional[float] = None
    lon: Optional[float] = None
    alt_m: Optional[float] = None
    alt_is_estimated: bool = False
    time_utc: Optional[datetime] = None
    time_is_estimated: bool = False
    along_route_m: Optional[float] = None
    segment_to_next: dict[str, Any] = field(default_factory=dict)
    properties: list[str] = field(default_factory=list)       # propertyType values read from the file only
    # TOP_OF_CLIMB / TOP_OF_DESCENT / LEVEL_OFF computed by profile.py (FPL2012); never mixed into `properties`
    estimated_properties: list[str] = field(default_factory=list)
    met: Optional[dict[str, float]] = None
    # change that applies from this point on (FPL Item 15): any of
    # speed_raw, speed_mps | speed_mach, level_raw, level_m, rules
    change: Optional[dict[str, Any]] = None
    resolved: bool = False
    source: Literal["file", "navdata", "coordinate_in_route", "estimated"] = "file"
    role: Literal["departure", "destination", "alternate", "enroute"] = "enroute"
    # filed: written in the flight plan (FIXM: always; FPL2012: written in Items 13/15/16).
    # False for points added by airway expansion or by the profile estimation (TOC/TOD).
    filed: bool = True
    via_airway: Optional[str] = None    # designator of the airway that added this point


def point_label(point: "RoutePoint") -> str:
    """Display label; ZZZZ/AFIL aerodromes are distinguished by role, unnamed points by property."""
    if point.name:
        suffix = {"departure": "DEP", "destination": "DEST", "alternate": "ALTN"}.get(point.role)
        if point.name in ("ZZZZ", "AFIL") and suffix:
            return f"{point.name} ({suffix})"
        return point.name
    short = {"TOP_OF_CLIMB": "TOC", "TOP_OF_DESCENT": "TOD"}
    labels = [short[p] for p in (*point.properties, *point.estimated_properties) if p in short]
    return "/".join(labels) if labels else "(unnamed)"


@dataclass
class FlightModel:
    source_format: Literal["FIXM", "FPL2012"]
    identification: Identification = field(default_factory=Identification)
    flight_rules: Optional[str] = None
    flight_type: Optional[str] = None
    aircraft: Aircraft = field(default_factory=Aircraft)
    capabilities: Capabilities = field(default_factory=Capabilities)
    departure: Departure = field(default_factory=Departure)
    destination: Destination = field(default_factory=Destination)
    cruise: Cruise = field(default_factory=Cruise)
    total_eet_s: Optional[int] = None
    takeoff_mass_kg: Optional[float] = None
    remarks: Optional[str] = None
    route_text: Optional[str] = None
    points: list[RoutePoint] = field(default_factory=list)
    truncated: bool = False        # Item 15 ended with T: destination is a marker only
    # FIXM without structured elements: points were built from routeText by the Item 15 resolver,
    # so there is no trajectory (no altitudes/times) and SID/STAR are not expanded
    route_from_text: bool = False
    # FIXM routeInformation/estimatedElapsedTime: [{location_type: region|point|longitude, location, elapsed_s}]
    estimated_elapsed_times: list[dict[str, Any]] = field(default_factory=list)
    route_changes: list[dict[str, Any]] = field(default_factory=list)  # derived from RoutePoint.change
    extensions: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    raw_fields: dict[str, Any] = field(default_factory=dict)
