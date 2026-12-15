# Test data – Flight plan viewer

All data is TEST-ONLY and NOT FOR OPERATIONAL USE.

## Case 1: EDDM → EDDL, UFO001, A319, FL320 (paired)

| File | Content |
|---|---|
| `fixm/EDDM-EDDL_UFO001_FFP.xml` | Official FIXM CCB example C-4 "Filed Flight Plan" (FF-ICE Msg 1.1 on FIXM 4.3). Copyright (c) 2024 Members of the FIXM CCB, BSD licence; keep the header. |
| `fpl2012/EDDM-EDDL_UFO001.fpl` | Hand-written ICAO FPL2012 equivalent of the same flight. |
| `navdata/mini_navdata.json` | Mini navdata extracted from the FIXM file: en-route fixes, airports, airways Y101/Z850/T854. SID/STAR points (DM060, DM063, BAM) deliberately excluded. |

### FIXM → FPL2012 mapping used (checked against the official mapping, see `docs/ats_fixm_mapping.md`)

| FIXM | FPL2012 |
|---|---|
| aircraftIdentification UFO001 | Item 7 |
| flightRulesCategory I, flightType S | Item 8 `IS` |
| icaoAircraftTypeDesignator A319, wakeTurbulence M | Item 9 `A319/M` |
| standardCapabilities STANDARD + navigation/communication codes | Item 10a `SDE2E3FGIJ1LOWXY` |
| surveillanceCapabilityCode B1 H | Item 10b `HB1` |
| departureAerodrome EDDM + EOBT 00:00Z | Item 13 `EDDM0000` |
| cruisingSpeed 395 KT, cruisingLevel FL320, route elements | Item 15 |
| destination EDDL, totalEstimatedElapsedTime 53 min, alternate EDDG | Item 16 `EDDL0053 EDDG` |
| performanceBasedCode | `PBN/` |
| communication/otherDatalinkCapabilities VM | `DAT/VM` (verified against official mapping) |
| surveillance/otherSurveillanceCapabilities A2 | `SUR/A2` (verified against official mapping) |
| EOBT date 2024-06-20 | `DOF/240620` |
| registration, aircraftAddress, operator/designatorIcao | `REG/`, `CODE/`, `OPR/` |
| flightPlanOriginator/name UFO | `ORGN/UFO` (official mapping: ORGN = originator name, NOT the AFTN linkage ABCDEFGH; changed 2026-12-15) |
| aircraftApproachCategory C | `PER/C` |
| remarks | `RMK/` |

FIXM-only (no FPL2012 equivalent): GUFI, IATA flight designator, takeoffMass, 4D trajectory (position, altitude, time, temperature, wind per point), TOP_OF_CLIMB / TOP_OF_DESCENT, SID/STAR intermediate points, alongRouteDistance.

### Expected results (use as acceptance tests)

FIXM parse:
- 22 trajectory points; first EDDM (48.35378, 11.78609, 441 m, 2024-06-20T00:10:00Z), last EDDL (51.28093, 6.75731, 41 m, +52:26).
- 2 unnamed points with propertyType TOP_OF_CLIMB (9754 m, +12:40) and TOP_OF_DESCENT (9754 m, +29:12).
- Max altitude 9754 m; total along-route distance 556 668 m.

FPL2012 parse + reconstruction with mini navdata:
- Item 15: speed N0395 (395 kt), level F320, SID GIVMI1N, STAR DOMUX2G.
- Airway expansion: Y101 GIVMI→INBED gives ERNAS, TALAL, ERMEL; Z850 LOHRE→ADEMI gives TEKTU, SOGMI, ARPEG, BADGO, ABILU; T854 ADEMI→DOMUX gives INBAX.
- Reconstructed path: EDDM, GIVMI, ERNAS, TALAL, ERMEL, INBED, REKDI, LOHRE, TEKTU, SOGMI, ARPEG, BADGO, ABILU, ADEMI, INBAX, DOMUX, EDDL = 17 points.
- SID and STAR are not expanded (EDDM→GIVMI and DOMUX→EDDL drawn as "procedure, not resolved").
- Diff vs FIXM: points only in FIXM = DM060, DM063, BAM, TOC, TOD.

## Case 1b: same flight with synthetic extensions (robustness)

`fixm/EDDM-EDDL_UFO001_FFP_with_test_extension.xml` is identical to case 1, except that the empty `<fx:enRoute/>` now contains two `fx:extension` elements with FICTITIOUS namespaces. It is NOT valid against the official XSD (those namespaces have no schema); it only tests the parser.

Note: the file binds the XMLSchema-instance namespace to the prefix `xs`, so `xsi:type` appears as `xs:type`. Resolve by namespace URI.

Expected:
- Core result and all 22 trajectory points identical to case 1.
- 2 extensions, both at hook `flight/enRoute`:
  1. type `{urn:example:test-extension-a:1.0}TestEnRouteExtensionType`; leaves: `localSectorRemark = TEST REMARK A`, `entryPoint/designator = LOHRE`, `entryPoint/estimatedTime = 2024-06-20T00:33:00Z`
  2. type `{urn:example:test-extension-b:1.0}OtherEnRouteExtensionType`; leaf: `flag = true`
- No crash, no change to the route; with "Hide extension data" on, the output equals case 1.

## Extended set (machine-readable expectations in `expected_results.json`)

Generate one pytest test per key in `expected_results.json`.

| Group | Files | Purpose |
|---|---|---|
| Amsterdam case | `fpl2012/EHAM-LFPG_TST100.fpl`, `fixm/EHAM-LFPG_TST100_FFP.xml` | Paired EHAM→LFPG flight with a coordinate-only route (no navdata needed except the two airports). FIXM trajectory is SYNTHETIC: 8 points in total = 6 route points (EHAM, 4 coordinate points, LFPG) + TOC + TOD; 6 of the 8 are unnamed and **not yet XSD-validated**: validate in step 9. Airports (incl. alternates) come from `navdata/test_airports.json` (approximate, TEST-ONLY, with `elev_m`). |
| Item 15 edge cases | `fpl2012/edge/e01`–`e11` + `navdata/test_fictitious_navdata.json` | Airway forward/reverse expansion, speed/level change, bearing/distance point, duplicate name, unknown point, IFR→VFR, truncation `T`, metric units, Mach, 7- and 11-character coordinates. All use DEP/DEST `ZZZZ` with coordinates in item 18 and fictitious `ZZ…` waypoints over the North Sea. |
| FIXM variants | `fixm/variants/f01_altitudes_in_feet.xml`, `f02_all_absolute_times.xml` | Same as case 1 but altitudes in FT, or all times absolute. Result after normalisation must equal case 1. |
| Malformed input | `malformed/m01`–`m04` | Missing item 16, non-flight-plan text, truncated XML, XML in another namespace. Expect a clear error message, never a crash. |

Caveat: the mini navdata comes from the FIXM file itself, so the en-route horizontal paths match by construction. The meaningful differences in this case are the procedures, the vertical profile, time and met data.
