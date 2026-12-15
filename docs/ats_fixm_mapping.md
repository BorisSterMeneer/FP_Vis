# ICAO ATS message (FPL2012) → FIXM 4.3 mapping

Reference for the parsers (steps 2–3), the decoded-fields tab (step 6) and the comparison (step 7).
Source: FIXM User Manual, "Mapping of ATS Fields to FIXM", https://docs.fixm.aero/#/ats-message-to-fixm-mapping/mapping-of-ats-fields-to-fixm
(retrieved 2026-12-15; condensed summary, check the source for details and conditions).

Paths are relative to the flight (`ffice:flight`). `<kind>` = trajectory/route kind under `routeTrajectoryGroup` (e.g. `desired`, `filed`, `agreed`).

The comparison uses normalized model fields for mapped values and labels raw-only comparisons explicitly.
Route structure is shown separately: named points match by name and role, coordinate tokens match unnamed
FIXM positions within 10 m (including when both positions are unnamed), and unnamed TOC/TOD match estimated counterparts by property. Matches are
one-to-one. Airway-expanded and estimated points are marked derived; estimated LEVEL_OFF points are excluded.
Altitude and time differences are B minus A. Route distance is the sum of great-circle legs and is unknown
if any position is unresolved. Filed EET, estimated airborne time and FIXM trajectory time are shown separately.
Absent FPL aircraft count means one; DEP/DEST and ALTN details are compared for special aerodromes only.
Speed, level and rules changes are compared next to their matched point; source-specific raw speed and level
strings do not affect the normalized change status. Truncated raw lists are marked not comparable.

## Items 7–16

| Item | Content | FIXM path |
|---|---|---|
| 7a | Aircraft identification | `flightIdentification/aircraftIdentification` |
| 7b/c | SSR mode and code | `enRoute/currentModeACode` |
| 8a | Flight rules | `flightRulesCategory` |
| 8b | Type of flight | `flightType` |
| 9a | Number of aircraft | `aircraft/aircraftType/aircraftCount` (sum, max 99) |
| 9b | Aircraft type | `aircraft/aircraftType/icaoAircraftTypeDesignator` (when not ZZZZ) |
| 9c | Wake category | `aircraft/wakeTurbulence` |
| 10a | Equipment | `aircraft/capabilities/standardCapabilities` + communication, datalink and navigation capability codes under `aircraft/capabilities` |
| 10b | Surveillance | `aircraft/capabilities/surveillance/surveillanceCapabilityCode` |
| 13a | Departure aerodrome | `departure/departureAerodrome/locationIndicator` (not AFIL/ZZZZ); `departure/airfileIndicator` (AFIL) |
| 13b | EOBT | `departure/estimatedOffBlockTime`; `departure/estimatedRouteStartTime` (AFIL) |
| 15a | Cruising speed | `routeTrajectoryGroup/<kind>/routeInformation/cruisingSpeed` |
| 15b | Cruising level | `routeTrajectoryGroup/<kind>/routeInformation/cruisingLevel` |
| 15c | Route | `routeTrajectoryGroup/<kind>/element` (structured) and/or `routeInformation/routeText` (free text) |
| 15c1 | SID | `element/routeDesignatorToNextElement/standardInstrumentDeparture` |
| 15c2 | ATS route (airway) | `element/routeDesignatorToNextElement/routeDesignator` |
| 15c3/4 | Significant point (incl. speed/level change point) | `element/elementStartPoint` |
| 15c5 | VFR/IFR change | `element/flightRulesChange` |
| 15c5 | DCT | `element/routeDesignatorToNextElement/otherRouteDesignator` = `DIRECT` |
| 15c5 | Truncation `T` | `element/routeTruncationIndicator` = `ROUTE_TRUNCATION` |
| 15c6 | Cruise climb | `element/elementStartPoint` + `routeChange/cruiseClimbStart/speed`, `lowerLevel`, `upperLevel` |
| 15c7 | STAR | `element/routeDesignatorToNextElement/standardInstrumentArrival` |
| 16a | Destination | `arrival/destinationAerodrome/locationIndicator` |
| 16b | Total EET | `routeTrajectoryGroup/<kind>/routeInformation/totalEstimatedElapsedTime` |
| 16c | Alternates | `arrival/destinationAerodromeAlternate/locationIndicator` (first two) |

## Item 18

| Key | FIXM path |
|---|---|
| STS | `specialHandling` |
| PBN | `aircraft/capabilities/navigation/performanceBasedCode` |
| NAV | `aircraft/capabilities/navigation/otherNavigationCapabilities` |
| COM | `aircraft/capabilities/communication/otherCommunicationCapabilities` |
| DAT | `aircraft/capabilities/communication/otherDatalinkCapabilities` |
| SUR | `aircraft/capabilities/surveillance/otherSurveillanceCapabilities` |
| DEP | `departure/departureAerodrome/name`, `referencePoint` or `referenceRelativePoint` (ZZZZ case) |
| DEST | `arrival/destinationAerodrome/name`, `referencePoint` or `referenceRelativePoint` (ZZZZ case) |
| DOF | No own element: date part of `departure/estimatedOffBlockTime` |
| REG | `aircraft/registration` (first only) |
| EET | `routeTrajectoryGroup/<kind>/routeInformation/estimatedElapsedTime` (location: region / point / longitude + elapsedTime); for 4D trajectory points `element/point4D/time/relativeTimeFromInitialPredictionPoint` |
| SEL | `aircraft/capabilities/communication/selectiveCallingCode` |
| TYP | `aircraft/aircraftType/otherAircraftType` (+ count) |
| CODE | `aircraft/aircraftAddress` |
| DLE | `routeTrajectoryGroup/<kind>/element/elementStartPoint` + `element/plannedDelay/delayValue` |
| OPR | `operator/designatorIcao`, else `operator/operatingOrganization/name` |
| ORGN | `flightPlanOriginator/name` |
| PER | `aircraft/aircraftApproachCategory` |
| ALTN | `arrival/destinationAerodromeAlternate/name`, `referencePoint` or `referenceRelativePoint` |
| RALT | `enRoute/alternateAerodrome` |
| TALT | `departure/takeOffAlternateAerodrome` |
| RIF | `arrival/reclearanceInFlight/routeToRevisedDestination`, `filedRevisedDestinationAerodrome` |
| RMK | `remarks` |

## Item 19

| Item | FIXM path |
|---|---|
| 19a Endurance | `supplementaryInformation/fuelEndurance` |
| 19b Persons on board | `supplementaryInformation/personsOnBoard` |
| 19c Emergency radio | `aircraft/capabilities/survival/emergencyRadioCapabilityType` |
| 19d Survival equipment | `aircraft/capabilities/survival/survivalEquipmentType` |
| 19e Jackets | `aircraft/capabilities/survival/lifeJacketType` |
| 19f Dinghies | `aircraft/capabilities/survival/dinghyInformation` |
| 19g Colours | `aircraft/coloursAndMarkings` |
| 19h Remarks | `aircraft/capabilities/survival/survivalEquipmentRemarks` |
| 19i Pilot in command | `supplementaryInformation/pilotInCommand/name` |

## FIXM-only (no FPL2012 counterpart)

GUFI, IATA flight designator, takeoffMass, 4D trajectory (position/altitude/time/met per point), TOP_OF_CLIMB / TOP_OF_DESCENT, alongRouteDistance, SID/STAR intermediate points.
