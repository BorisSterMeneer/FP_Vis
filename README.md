# Flight Plan Viewer

Flight Plan Viewer is a local desktop-browser tool for reading and comparing:

- FIXM 4.3 / FF-ICE Filed Flight Plan XML files
- ICAO FPL2012 text files

It shows both plans on a globe, draws an altitude/distance profile, and compares decoded fields and route points.

**NOT FOR OPERATIONAL USE.** The parser and bundled navigation data are for study and testing only.

![Flight Plan Viewer with an FPL2012 plan and FIXM plan loaded](docs/screenshot.png)

## Requirements

- Python 3.10 or newer
- Internet access for the Cesium and Plotly browser libraries
- A modern browser
- Git, if you clone the repository

The application starts a local Flask server on `127.0.0.1:5000`. Flight-plan data is not uploaded by the application.

## Installation

Clone the repository and enter the project directory:

```sh
git clone https://github.com/BorisSterMeneer/FP_Vis.git
cd FP_Vis
```

### Windows

Double-click `start.bat`, or run it from Command Prompt:

```bat
start.bat
```

The script creates `.venv`, installs `requirements.txt` on the first run, starts the application, and opens the browser.

### macOS and Linux

Create and activate a virtual environment:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

You can also install dependencies and run the app without an activated environment:

```sh
python -m pip install -r requirements.txt
python app.py
```

The browser should open automatically. If it does not, visit <http://127.0.0.1:5000/>.

To stop the server, press `Ctrl+C` in the terminal.

## Loading flight plans

The app provides two loading slots:

- **Flight A**: blue
- **Flight B**: orange

You can:

1. Drop a file onto a slot.
2. Use the file picker in the slot.
3. Load one plan for a single-file view or two plans for comparison.

Accepted file types are `.xml`, `.fpl`, and `.txt`. Each upload is limited to 5 MB.

The format is detected automatically:

- FIXM XML when the XML uses the FIXM namespaces
- FPL2012 when the text starts with `(FPL`
- An invalid or unsupported file produces a readable error

Use **Remove** below a slot to clear it.

## Reading the visualization

### Globe

- Solid blue or orange lines represent values read from the file.
- Dashed lines represent FPL2012 altitudes and times estimated by the profile model.
- Dotted grey lines represent unresolved SID or STAR procedure segments.
- Missing or unresolved points create a gap rather than a guessed location.
- Airway-added points use smaller markers.

Use **Vertical exaggeration** to scale displayed altitudes from 1x to 20x. The default is 5x.
Use **Fly to route** to frame the loaded route(s).

Click a point marker to open a popup with latitude, longitude, altitude, time, route distance, source, properties, and MET data when present.

### Profile chart

The profile chart plots flight level against along-route distance in nautical miles.

For FPL2012 plans, the estimated profile assumes:

- Departure airport elevation from navdata, or 0 m if unavailable
- 400 ft per nautical mile climb by default
- 318 ft per nautical mile descent by default
- A 10-minute taxi time before estimated airborne time
- The filed speed for estimated time between points

Estimated top-of-climb and top-of-descent points are marked `TOC` and `TOD`.

## Side-panel tabs

### Summary

Shows the main readable fields: callsign, operator, aircraft, flight rules, route, EOBT, cruise speed and level, EET, alternates, equipment, remarks, and warnings.

### Decoded fields

Shows every available field with:

- the value as written in the source file
- a plain-English explanation
- the location or item in the source format

Use **Show fields that are not in this file** to include fields available in the decoded field model but absent from the loaded source.

### Comparison

When Flight A and Flight B are loaded, the comparison tab includes:

- normalized field comparison
- field status: same, different, only in A, or only in B
- route-point comparison
- altitude and time differences for matched points
- summary metrics for point count, maximum altitude, total distance, and total time

FIXM-only and FPL2012-only fields are distinguished. Unnamed FIXM top-of-climb/top-of-descent points are matched to the corresponding estimated FPL2012 points.

### Extensions and warnings

Lists unresolved points, parse assumptions, and FIXM extension data.

FIXM extensions are kept as source information, not interpreted semantically. Enable **Hide extension data** to strip extension entries from the displayed model and decoded panel.

## Navdata

The project does not invent coordinates for named waypoints.

Navdata sources are loaded from:

1. `data/navdata/*.json` and `data/navdata/*.csv`
2. the test-only data in `testdata/navdata/`

Test navigation data is deliberately marked in the UI by:

**TEST navdata in use - not real data**

The bundled mini navdata is based on test plans and is not suitable for operational navigation.

Optional public OurAirports data can be downloaded with:

```sh
python tools/fetch_ourairports.py
```

Do not place unlicensed navigation datasets in the repository. Only add other navdata sources after checking their licence.

## Optional Cesium Ion configuration

By default, the globe uses Cesium's bundled Natural Earth imagery and needs no Ion token.

To use Cesium Ion instead, copy `config.example.json` to `config.json` beside `app.py` and add a token:

```json
{
  "cesium_ion_token": "YOUR_TOKEN"
}
```

`config.json` is local configuration and is not committed to the repository.

## Running the tests

### Windows

```bat
.venv\Scripts\python.exe -m pytest -q
```

### macOS and Linux

```sh
python -m pytest -q
```

The test suite covers FIXM and FPL2012 parsing, route resolution, profiles, comparison, scene construction, malformed input, XML entity safety, extensions, and the bundled test cases.

## Limitations

- This viewer is educational and test-only.
- FPL2012 estimates altitude and time; it does not provide measured vertical-profile or MET data.
- SID and STAR procedures are not expanded in the MVP.
- Magnetic variation and wind-corrected times are not applied.
- Unknown named waypoints remain unresolved and are never assigned guessed coordinates.
- No flight-plan editing or operational validation is provided.
- FIXM XSD validation, when official schemas are available locally, is not a substitute for operational approval.

## Privacy

The Flask server listens only on `127.0.0.1`, and the application does not upload flight plans. Browser libraries are loaded from external CDNs, so Cesium and Plotly asset requests require internet access.
