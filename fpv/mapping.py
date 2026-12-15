"""FPL2012 (ICAO ATS message) <-> FIXM 4.3 field mapping, as data.

Source: docs/ats_fixm_mapping.md (official mapping, https://docs.fixm.aero/#/ats-message-to-fixm-mapping/).
This table is the single source for decode.py (step 6) and diff.py (step 7). tests/test_mapping.py checks that
`item`, `content` and `fixm` of every row are identical to the tables in the document, so the two cannot drift.

`model_fields` is the only addition made here: dotted FlightModel attributes that hold the normalised value on
both sides (empty: not modelled, compare the raw field instead). A path ending in a list attribute of RoutePoint
is prefixed with "points.". `fixm` paths are relative to ffice:flight; `<kind>` is the trajectory kind
(desired, filed, agreed, ...).
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class FieldMapping:
    section: str                 # "items7-16" | "item18" | "item19"
    item: str                    # "7a", "15c5", "ORGN", "19a"
    content: str                 # "" for Item 18 (the key is the item)
    fixm: str                    # as written in the document
    model_fields: tuple[str, ...] = ()

    @property
    def fixm_paths(self) -> tuple[str, ...]:
        return tuple(re.findall(r"`([^`]+)`", self.fixm))

    @property
    def fpl_raw_key(self) -> str:
        """Key in FlightModel.raw_fields of an FPL2012 model."""
        if self.section == "item18":
            return f"item18/{self.item}"
        number = re.match(r"\d+", self.item)[0]
        return f"item{number}"

    def fixm_raw_keys(self, kind: str = "desired") -> tuple[str, ...]:
        """Keys in FlightModel.raw_fields of a FIXM model (paths without extension content, `<kind>` filled in)."""
        return tuple(
            path.replace("routeTrajectoryGroup/<kind>", f"routeTrajectoryGroup/{kind}")
            for path in self.fixm_paths
        )


def _m(section: str, item: str, content: str, fixm: str, *model_fields: str) -> FieldMapping:
    return FieldMapping(section, item, content, fixm, model_fields)


_I = "items7-16"
_18 = "item18"
_19 = "item19"

FIELD_MAPPINGS: tuple[FieldMapping, ...] = (
    _m(_I, "7a", "Aircraft identification", "`flightIdentification/aircraftIdentification`", "identification.callsign"),
    _m(_I, "7b/c", "SSR mode and code", "`enRoute/currentModeACode`", "identification.ssr_code"),
    _m(_I, "8a", "Flight rules", "`flightRulesCategory`", "flight_rules"),
    _m(_I, "8b", "Type of flight", "`flightType`", "flight_type"),
    _m(_I, "9a", "Number of aircraft", "`aircraft/aircraftType/aircraftCount` (sum, max 99)", "aircraft.count"),
    _m(_I, "9b", "Aircraft type", "`aircraft/aircraftType/icaoAircraftTypeDesignator` (when not ZZZZ)", "aircraft.type"),
    _m(_I, "9c", "Wake category", "`aircraft/wakeTurbulence`", "aircraft.wake_category"),
    _m(_I, "10a", "Equipment",
       "`aircraft/capabilities/standardCapabilities` + communication, datalink and navigation capability codes under `aircraft/capabilities`",
       "capabilities.standard", "capabilities.comm", "capabilities.datalink", "capabilities.nav"),
    _m(_I, "10b", "Surveillance", "`aircraft/capabilities/surveillance/surveillanceCapabilityCode`",
       "capabilities.surveillance"),
    _m(_I, "13a", "Departure aerodrome",
       "`departure/departureAerodrome/locationIndicator` (not AFIL/ZZZZ); `departure/airfileIndicator` (AFIL)",
       "departure.aerodrome"),
    _m(_I, "13b", "EOBT",
       "`departure/estimatedOffBlockTime`; `departure/estimatedRouteStartTime` (AFIL)", "departure.eobt"),
    _m(_I, "15a", "Cruising speed", "`routeTrajectoryGroup/<kind>/routeInformation/cruisingSpeed`",
       "cruise.speed_mps", "cruise.speed_mach"),
    _m(_I, "15b", "Cruising level", "`routeTrajectoryGroup/<kind>/routeInformation/cruisingLevel`", "cruise.level_m"),
    _m(_I, "15c", "Route",
       "`routeTrajectoryGroup/<kind>/element` (structured) and/or `routeInformation/routeText` (free text)",
       "points", "route_text"),
    _m(_I, "15c1", "SID", "`element/routeDesignatorToNextElement/standardInstrumentDeparture`",
       "points.segment_to_next"),
    _m(_I, "15c2", "ATS route (airway)", "`element/routeDesignatorToNextElement/routeDesignator`",
       "points.segment_to_next"),
    _m(_I, "15c3/4", "Significant point (incl. speed/level change point)", "`element/elementStartPoint`",
       "points", "points.change"),
    _m(_I, "15c5", "VFR/IFR change", "`element/flightRulesChange`", "points.change.rules"),
    _m(_I, "15c5", "DCT", "`element/routeDesignatorToNextElement/otherRouteDesignator` = `DIRECT`",
       "points.segment_to_next"),
    _m(_I, "15c5", "Truncation `T`", "`element/routeTruncationIndicator` = `ROUTE_TRUNCATION`", "truncated"),
    _m(_I, "15c6", "Cruise climb",
       "`element/elementStartPoint` + `routeChange/cruiseClimbStart/speed`, `lowerLevel`, `upperLevel`",
       "points.change.cruise_climb"),
    _m(_I, "15c7", "STAR", "`element/routeDesignatorToNextElement/standardInstrumentArrival`",
       "points.segment_to_next"),
    _m(_I, "16a", "Destination", "`arrival/destinationAerodrome/locationIndicator`", "destination.aerodrome"),
    _m(_I, "16b", "Total EET", "`routeTrajectoryGroup/<kind>/routeInformation/totalEstimatedElapsedTime`",
       "total_eet_s"),
    _m(_I, "16c", "Alternates", "`arrival/destinationAerodromeAlternate/locationIndicator` (first two)",
       "destination.alternates"),

    _m(_18, "STS", "", "`specialHandling`", "capabilities.special_handling"),
    _m(_18, "PBN", "", "`aircraft/capabilities/navigation/performanceBasedCode`", "capabilities.pbn"),
    _m(_18, "NAV", "", "`aircraft/capabilities/navigation/otherNavigationCapabilities`", "capabilities.other_nav"),
    _m(_18, "COM", "", "`aircraft/capabilities/communication/otherCommunicationCapabilities`",
       "capabilities.other_comm"),
    _m(_18, "DAT", "", "`aircraft/capabilities/communication/otherDatalinkCapabilities`",
       "capabilities.other_datalink"),
    _m(_18, "SUR", "", "`aircraft/capabilities/surveillance/otherSurveillanceCapabilities`",
       "capabilities.other_surveillance"),
    _m(_18, "DEP", "", "`departure/departureAerodrome/name`, `referencePoint` or `referenceRelativePoint` (ZZZZ case)",
       "departure.name", "departure.lat", "departure.lon"),
    _m(_18, "DEST", "", "`arrival/destinationAerodrome/name`, `referencePoint` or `referenceRelativePoint` (ZZZZ case)",
       "destination.name", "destination.lat", "destination.lon"),
    _m(_18, "DOF", "", "No own element: date part of `departure/estimatedOffBlockTime`", "departure.eobt"),
    _m(_18, "REG", "", "`aircraft/registration` (first only)", "identification.registration"),
    _m(_18, "EET", "",
       "`routeTrajectoryGroup/<kind>/routeInformation/estimatedElapsedTime` (location: region / point / longitude + elapsedTime); for 4D trajectory points `element/point4D/time/relativeTimeFromInitialPredictionPoint`",
       "estimated_elapsed_times"),
    _m(_18, "SEL", "", "`aircraft/capabilities/communication/selectiveCallingCode`", "capabilities.selcal"),
    _m(_18, "TYP", "", "`aircraft/aircraftType/otherAircraftType` (+ count)"),
    _m(_18, "CODE", "", "`aircraft/aircraftAddress`", "identification.aircraft_address"),
    _m(_18, "DLE", "",
       "`routeTrajectoryGroup/<kind>/element/elementStartPoint` + `element/plannedDelay/delayValue`"),
    _m(_18, "OPR", "", "`operator/designatorIcao`, else `operator/operatingOrganization/name`",
       "identification.operator"),
    _m(_18, "ORGN", "", "`flightPlanOriginator/name`", "identification.originator"),
    _m(_18, "PER", "", "`aircraft/aircraftApproachCategory`", "aircraft.approach_category"),
    _m(_18, "ALTN", "",
       "`arrival/destinationAerodromeAlternate/name`, `referencePoint` or `referenceRelativePoint`",
       "destination.alternates_info"),
    _m(_18, "RALT", "", "`enRoute/alternateAerodrome`"),
    _m(_18, "TALT", "", "`departure/takeOffAlternateAerodrome`"),
    _m(_18, "RIF", "", "`arrival/reclearanceInFlight/routeToRevisedDestination`, `filedRevisedDestinationAerodrome`"),
    _m(_18, "RMK", "", "`remarks`", "remarks"),

    _m(_19, "19a", "Endurance", "`supplementaryInformation/fuelEndurance`"),
    _m(_19, "19b", "Persons on board", "`supplementaryInformation/personsOnBoard`"),
    _m(_19, "19c", "Emergency radio", "`aircraft/capabilities/survival/emergencyRadioCapabilityType`"),
    _m(_19, "19d", "Survival equipment", "`aircraft/capabilities/survival/survivalEquipmentType`"),
    _m(_19, "19e", "Jackets", "`aircraft/capabilities/survival/lifeJacketType`"),
    _m(_19, "19f", "Dinghies", "`aircraft/capabilities/survival/dinghyInformation`"),
    _m(_19, "19g", "Colours", "`aircraft/coloursAndMarkings`"),
    _m(_19, "19h", "Remarks", "`aircraft/capabilities/survival/survivalEquipmentRemarks`"),
    _m(_19, "19i", "Pilot in command", "`supplementaryInformation/pilotInCommand/name`"),
)

# FIXM content without an FPL2012 counterpart (document section "FIXM-only"): (name, FlightModel fields)
FIXM_ONLY: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("GUFI", ("identification.gufi",)),
    ("IATA flight designator", ("identification.iata_designator",)),
    ("takeoffMass", ("takeoff_mass_kg",)),
    ("4D trajectory (position/altitude/time/met per point)", ("points",)),
    ("TOP_OF_CLIMB / TOP_OF_DESCENT", ("points.properties",)),
    ("alongRouteDistance", ("points.along_route_m",)),
    ("SID/STAR intermediate points", ("points",)),
)


def mappings_for(section: str | None = None) -> tuple[FieldMapping, ...]:
    return FIELD_MAPPINGS if section is None else tuple(m for m in FIELD_MAPPINGS if m.section == section)


def mapping_by_item(item: str) -> tuple[FieldMapping, ...]:
    """All rows of an item id ('15c5' has three: VFR/IFR, DCT, truncation)."""
    return tuple(m for m in FIELD_MAPPINGS if m.item == item)


def model_pairs() -> tuple[FieldMapping, ...]:
    """Rows with a normalised model value on both sides: the field comparison of diff.py iterates over these."""
    return tuple(m for m in FIELD_MAPPINGS if m.model_fields)
