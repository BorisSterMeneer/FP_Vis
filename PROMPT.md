# Build prompt: Flight Plan Viewer (FPL2012 vs FIXM 4.3)

You are building a small local tool from scratch. Read this whole document before writing code. Work in the steps at the end, and after each step run the tests and show me the result before moving on.

## 1. Goal

A local desktop-browser tool that lets a non-programmer drop in a flight plan file and see:

1. the flight path as a **3D line on a globe**,
2. the flight plan fields **decoded into readable text**,
3. the **difference** between the same flight expressed as an ICAO FPL2012 message and as a FIXM 4.3 / FF-ICE Filed Flight Plan, by loading both and overlaying them.

Purpose is **insight and education, not operational use**. Show a clear "NOT FOR OPERATIONAL USE" label in the UI. Correctness of parsing matters; operational-grade navdata does not.

## 2. Users and environment

- User: a domain expert in air traffic, not a developer. Must work with `git clone`, `pip install -r requirements.txt`, `python app.py`, then the browser opens automatically.
- Laptop with Python 3.10+ and internet access. Windows is likely; must be cross-platform.
- Runs on `localhost` only. No telemetry, no uploading of flight plans anywhere.

## 3. Tech stack (use this unless you have a strong reason; ask first)

- Backend: Python, **Flask** (serve page + one parse API). XML parsing with **`lxml`** (needed to resolve `xsi:type` QNames for extensions, and for optional XSD validation).
- Frontend: one HTML page + vanilla JS (no build step, no npm).
  - **CesiumJS** from the official CDN for the globe. Must work **without** a Cesium Ion token: use the Natural Earth II imagery bundled with Cesium (`TileMapServiceImageryProvider` with `Cesium.buildModuleUrl("Assets/Textures/NaturalEarthII")`) or OpenStreetMap tiles. If an Ion token is present in an optional `config.json`, use Ion imagery/terrain instead.
  - **Plotly.js** (CDN) for the 2D vertical profile chart.
- Tests: `pytest`.

## 4. Repository layout

```
app.py                  # starts Flask, opens browser
fpv/
  model.py              # canonical data model (dataclasses)
  detect.py             # format auto-detection
  parse_fixm.py         # FIXM 4.3 / FF-ICE parser
  parse_fpl2012.py      # ICAO FPL2012 message parser (items 7-19)
  route.py              # Item 15 tokenizer + resolver (navdata lookup, airway expansion)
  navdata.py            # navdata loading (JSON + OurAirports CSV)
  profile.py            # estimated vertical profile for FPL2012
  decode.py             # human-readable decoding of codes (item 10, 18, PBN, etc.)
  diff.py               # comparison of two FlightModels
static/index.html, static/app.js, static/style.css
data/navdata/           # navdata files
testdata/               # provided test files (see section 9)
tests/
```

## 5. Canonical data model (`model.py`)

Both parsers produce the same `FlightModel`. Normalise all units internally: metres, m/s, degrees, UTC datetimes, durations as seconds.

```
FlightModel
  source_format: "FIXM" | "FPL2012"
  identification: callsign, operator, iata_designator?, gufi?, registration?, aircraft_address?
  flight_rules, flight_type
  aircraft: type, count, wake_category, approach_category?
  capabilities: comm[], datalink[], nav[], pbn[], surveillance[], standard: bool, other: {key: value}
  departure: aerodrome, eobt (datetime)
  destination: aerodrome, alternates[]
  cruise: speed_mps, speed_raw ("N0395"/"395 KT"), level_m, level_raw ("F320")
  total_eet_s
  takeoff_mass_kg?
  remarks
  route_text?            # Item 15 string if present
  points: [RoutePoint]
  extensions: [{namespace, path, xml_snippet}]   # unknown/extension elements, kept verbatim
  warnings: [str]        # unresolved points, assumptions, parse issues
  raw_fields: {}         # every source field, for the "all fields" table

RoutePoint
  name?                  # designator or ICAO location indicator; None for TOC/TOD
  kind: "airport" | "fix" | "navaid" | "coordinate" | "trajectory_point"
  lat, lon               # may be None if unresolved
  alt_m?, alt_is_estimated: bool
  time_utc?, time_is_estimated: bool
  along_route_m?
  segment_to_next: {type: "SID"|"STAR"|"AIRWAY"|"DCT", designator?}
  properties: []         # e.g. TOP_OF_CLIMB, TOP_OF_DESCENT, AIRPORT_REFERENCE_LOCATION
  met?: {temp_c, wind_dir_deg, wind_speed_mps}
  resolved: bool
  source: "file" | "navdata" | "coordinate_in_route" | "estimated"
```

## 6. FIXM parser (`parse_fixm.py`)

Target: FF-ICE Messages 1.1 on FIXM 4.3 (Filed Flight Plan template). Namespaces:

- `ffice` = `http://www.fixm.aero/app/ffice/1.1`
- `fb` = `http://www.fixm.aero/base/4.3`
- `fx` = `http://www.fixm.aero/flight/4.3`

Root: `ffice:FficeMessage`, the flight is `ffice:flight`. Key paths (relative to `ffice:flight`):

- `fx:aircraft/fx:aircraftType/fx:icaoAircraftTypeDesignator`, `fx:aircraftCount`, `fx:wakeTurbulence`, `fx:aircraftApproachCategory`, `fx:registration`, `fx:aircraftAddress`
- `fx:aircraft/fx:capabilities/fx:communication|fx:navigation|fx:surveillance/*` (space-separated code lists), `fx:standardCapabilities`
- `fx:departure/fx:departureAerodrome/fb:locationIndicator`, `fx:departure/fx:estimatedOffBlockTime`
- `fx:arrival/fx:destinationAerodrome/fb:locationIndicator`, `fx:arrival/fx:destinationAerodromeAlternate/fb:locationIndicator` (0..n)
- `fx:flightIdentification/fx:aircraftIdentification`, `fx:gufi`, `fx:iataFlightDesignator/*`
- `fx:flightRulesCategory`, `fx:flightType`, `fx:operator/fb:designatorIcao`, `fx:remarks`, `fx:flightPlanOriginator`
- Route/trajectory: `fx:routeTrajectoryGroup/fx:desired` (also handle `fx:filed`, `fx:agreed` and others if present; show which one is displayed and allow switching):
  - `fx:element` (ordered list). Per element:
    - `fx:alongRouteDistance@uom`
    - `fx:elementStartPoint/fb:designatedPoint/fb:designator` or `.../fb:aerodromeReferencePoint/fb:locationIndicator`; may be **absent** (e.g. TOC/TOD points)
    - `fx:point4D/fx:position/fb:pos` = `"lat lon"` (EPSG:4326, lat first)
    - `fx:point4D/fx:level/fb:altitude@uom` (M or FT) or `fb:flightLevel@uom=FL`
    - `fx:point4D/fx:time/fx:absoluteTime` (ISO datetime) **or** `fx:relativeTimeFromInitialPredictionPoint` (ISO 8601 duration like `P0Y0M0DT0H1M58S`, relative to the first point's absolute time)
    - `fx:point4D/fx:metData/fx:temperature|windDirection|windSpeed` with `@uom`
    - `fx:point4D/fx:pointProperty/fx:propertyType` (0..n)
    - `fx:routeDesignatorToNextElement/` one of: `fx:standardInstrumentDeparture/fb:designator`, `fx:standardInstrumentArrival/fb:designator`, `fx:routeDesignator` (airway, text), `fx:otherRouteDesignator` (`DIRECT`)
  - `fx:routeInformation/fx:cruisingLevel`, `fx:cruisingSpeed@uom`, `fx:totalEstimatedElapsedTime`
  - `fx:takeoffMass@uom`
- Message-level: `ffice:type`, `ffice:uniqueMessageIdentifier`, `ffice:operatorFlightPlanVersion`.

Robustness rules:

- Convert all values using their `uom` attribute. Unknown uom → warning, keep raw.
- **Extensions** (FIXM extension mechanism, see https://docs.fixm.aero/#/general-guidance/extensions):
  - FIXM Core classes have class-specific extension hooks: child elements named `extension` (e.g. `fx:enRoute/fx:extension`). An extension is applied with an `xsi:type` attribute on that element, e.g. `<fx:extension xsi:type="xmp:ExampleExtensionType">`, and its content is in the extension's own namespace. Several extensions (different namespaces) may coexist in one document, also on the same hook.
  - By the FIXM rules an extension may only *supplement* Core, never redefine it. So: parse Core exactly as without extensions; extensions never change Core values or the route/trajectory.
  - Detect every element whose local name is `extension`, in any namespace, anywhere in the tree. Store per extension: hook location (XPath of the parent, e.g. `flight/enRoute`), the `xsi:type` value resolved to `{namespace URI}LocalName`, the extension namespace, and the content as a pretty-printed XML snippet plus a flattened list of `path = value` leaves.
  - **Resolve `xsi:type` by namespace URI, not by prefix.** The provided example binds the XMLSchema-instance namespace to the prefix `xs`, not `xsi`. The QName value of `xsi:type` must be resolved with the in-scope namespace map of that element. ElementTree drops prefix mappings, so use **`lxml`** (`element.nsmap`) for parsing; `lxml` is therefore a required dependency.
  - Also store any other element in a namespace outside `ffice`/`fb`/`fx` that is not inside an `extension` element, with a warning ("non-standard element").
  - UI: group extension data by namespace in the "Extensions & warnings" tab, and also show it next to the Core data it extends (e.g. an `enRoute` extension appears under the en-route section of the decoded fields, marked "extension"). Known namespaces get a friendly name via a small registry dict (`EXTENSION_REGISTRY = {namespace_uri: "EUROCONTROL extension", ...}`), empty by default; unknown namespaces are shown as their URI.
  - Optional toggle "Hide extension data" (equivalent to stripping all `*:extension` elements).
  - Do not try to interpret extension fields semantically in the MVP. Once the extension XSDs are available, a later step may add decoders per namespace.
- Also accept FIXM files where the route is only given as text (an Item 15 string) without positions: then pass it to the Item 15 resolver (section 7).
- Unknown elements: keep in `raw_fields`, never crash.
- Optional XSD validation (button "Validate"): validate with `lxml` against the official schemas from fixm.aero (FFICE-Msg-1.1.0 release, `FiledFlightPlan.xsd`) if the user has downloaded them into `data/schemas/`. Show the result; never block display on validation failure.

## 7. FPL2012 parser (`parse_fpl2012.py`, `route.py`)

Input: plain-text ATS FPL message `(FPL-...)`, possibly multiline, items separated by `-`. Be careful: `-` also occurs inside item 18 values in rare cases; split on `\n-` or ` -` at item boundaries using the fixed item order.

Items: 7 (callsign, optional SSR mode/code `/A1234`), 8 (flight rules + type), 9 (number, type, `/` wake), 10 (`10a/10b`), 13 (ADEP + EOBT HHMM), 15 (route), 16 (ADES + total EET HHMM + up to 2 alternates), 18 (`KEY/value` pairs; values can contain spaces; keys in this order: STS PBN NAV COM DAT SUR DEP DEST DOF REG EET SEL TYP CODE DLE OPR ORGN PER ALTN RALT TALT RIF RMK), 19 optional.

Item 15 tokenizer must handle:

| Token | Example | Meaning |
|---|---|---|
| Initial speed/level | `N0395F320` | speed N(kt)/K(km/h)/M(Mach x100); level F(FL)/A(100 ft)/S(10 m)/M(10 m)/VFR |
| Named point | `GIVMI`, `BAM` | 2-5 letters, lookup in navdata |
| Point with speed/level change | `ADEMI/N0400F340` | |
| Coordinates | `52N005E`, `5230N00510E` | resolve directly, no navdata |
| Bearing/distance | `BAM090025` | 3-digit magnetic bearing + 3-digit NM from point; ignore magnetic variation for now (warning) |
| Airway | `Y101`, `UL980`, `Z850`, `T854` | expand all points between previous and next point from navdata |
| Direct | `DCT` | great-circle segment |
| SID / STAR | `GIVMI1N`, `DOMUX2G` | first / last token pattern: letters + digit + letter; NOT expanded in MVP; mark segment as SID/STAR "unresolved procedure" |
| Rules change | `VFR`, `IFR` | |
| Cruise climb | `C/...` | parse, warning, not drawn |
| Truncation | `T` | route stops |

Resolution order per point: coordinates in token → navdata lookup → unresolved (skip, add warning; draw a gap, never guess).

Duplicate names: if a navdata name has multiple entries, pick the one closest to the previous resolved point.

Airway expansion: navdata airway = ordered list of point names. Take the sub-sequence between entry and exit point (either direction). If entry or exit is not on the airway → warning, draw DCT.

## 8. Vertical profile and time estimation for FPL2012 (`profile.py`)

FPL2012 only gives cruise level. Estimate:

- Airport elevation from navdata (OurAirports `elevation_ft`), else 0.
- Climb at a configurable gradient (default 400 ft per NM), descent at default 318 ft per NM (3:1 rule), cruise at the filed level. If the route is too short, peak where climb and descent meet.
- Insert estimated TOC/TOD points.
- Times: EOBT + configurable taxi time (default 10 min), then distance / filed TAS (no wind).
- Mark all of this `alt_is_estimated` / `time_is_estimated` and draw estimated parts **dashed**.

## 9. Navdata (`navdata.py`)

- Primary for tests: `testdata/navdata/mini_navdata.json` with `{points: {NAME: {type, lat, lon}}, airways: {NAME: [ordered point names]}, procedures: {}}`. Support multiple files merged; names map to a list to allow duplicates.
- Airports: optionally load OurAirports `airports.csv` (public domain) from `data/navdata/`; provide a script `tools/fetch_ourairports.py` to download it. Do not commit large data files.
- Do not invent coordinates for real named waypoints. If a name is missing, it is unresolved.
- Any other navdata source: ask me first (licence check).

## 10. UI (`static/`)

Layout: globe (left, ~65%), side panel (right) with tabs, profile chart below the globe.

- Drop zone + file picker accepting `.xml` and `.fpl`/`.txt`. Up to two flight plans loaded at once (slot A, slot B). Auto-detect format: XML with `fixm.aero` namespace → FIXM; text starting with `(FPL` → FPL2012; else clear error.
- Globe:
  - Each flight a polyline with `arcType: GEODESIC`, height = altitude x vertical exaggeration (slider 1–20, default 5).
  - Colour per slot; FIXM solid, estimated parts dashed; SID/STAR unresolved segments dotted grey.
  - Point markers with labels; click → popup with all point data (name, lat/lon, altitude in m and ft/FL, time, met, source).
  - "Fly to route" button; curtain/wall from line to ground optional toggle.
- Profile chart: altitude (FL) vs along-route distance (NM) for both slots, estimated parts dashed, TOC/TOD marked.
- Side panel tabs:
  1. **Summary**: callsign, type, route, EOBT, EET, cruise, alternates, in readable form.
  2. **Decoded fields**: every field with raw value + plain-language explanation (e.g. item 10 letter codes, PBN codes, wake category). Put decode tables in `decode.py` as data.
  3. **Comparison** (when two are loaded): table per field with A, B, and status (same / different / only in A / only in B). Second table per route point: present in both, only in A, only in B; for matched points show altitude and time difference.
  4. **Extensions & warnings**.
- Units toggle: metric / aviation (ft, FL, kt, NM).
- Labels and explanations in English; keep strings in one dict so a Dutch translation is easy later.

## 11. Comparison (`diff.py`)

- Field comparison on normalised values, with an explicit mapping table FIXM ↔ FPL2012 item (as data, documented). Fields without a counterpart are "only in FIXM" / "only in FPL2012".
- Point matching by name; unnamed FIXM points (TOC/TOD) matched to estimated TOC/TOD of FPL2012 by property.
- Summary metrics: number of points each, max altitude, total distance, total time.

## 12. Test data (provided in `testdata/`, read `testdata/README.md`)

- `fixm/EDDM-EDDL_UFO001_FFP.xml`: official FIXM CCB example (Munich–Düsseldorf).
- `fpl2012/EDDM-EDDL_UFO001.fpl`: FPL2012 equivalent of the same flight.
- `navdata/mini_navdata.json`: navdata for this route.
- `README.md` contains **expected results**. Turn every expected result into a pytest test.

## 13. Steps (stop after each, run tests, report)

1. Skeleton: repo layout, `model.py`, `requirements.txt`, `app.py` serving an empty page. `python app.py` opens the browser.
2. FIXM parser + tests against the expected results.
3. FPL2012 parser + Item 15 tokenizer + resolver + airway expansion + tests (17 resolved points, SID/STAR not expanded).
4. Profile/time estimation + tests (monotonic climb to FL320, TOC/TOD present, flagged estimated).
5. Globe view for one file, then two files overlaid; profile chart.
6. Side panel: summary, decoded fields.
7. Comparison tab + `diff.py` tests (only-in-FIXM points: DM060, DM063, BAM, TOC, TOD).
8. Extensions/warnings panel; robustness tests: `testdata/fixm/EDDM-EDDL_UFO001_FFP_with_test_extension.xml` (see `testdata/README.md`) must give exactly the same Core result and route as the file without extension, plus the extension entries listed in the README; an FPL with an unknown waypoint must show a warning and a gap.
9. Second test case **departing Amsterdam (EHAM)**: create a FIXM Filed Flight Plan and the matching FPL2012, based on the structure of the provided example. Use only coordinate waypoints (e.g. `5230N00440E`) or points from a navdata source I approve; do not invent coordinates for real waypoint names. Validate the FIXM file against the official XSD (download the FFICE-Msg-1.1.0 schemas from fixm.aero into `data/schemas/`). Add expected results and tests.
10. README for the end user (install, run, how to use, limitations), with a screenshot.

## 14. Acceptance criteria

- `pip install -r requirements.txt && python app.py` works on a clean machine with Python 3.10+; browser opens; no Ion token needed.
- Both test files load, render on the globe and overlay correctly; profile chart shows FIXM measured vs FPL2012 estimated.
- All expected results in `testdata/README.md` are covered by passing tests.
- No crash on malformed input: clear error message in the UI instead.
- Everything estimated or unresolved is visibly marked as such.

## 15. Out of scope (MVP)

SID/STAR expansion, magnetic variation, wind-corrected times, other FF-ICE message types (but keep the parser structured so they can be added), operational navdata, editing flight plans.
