# FlightPlan Visualizer

A small local web app for viewing and comparing FIXM and ICAO FPL2012 flight plans.

## Quick start

1. Install Git and Python 3.10 or newer.
2. Clone the repository and enter its folder:

   ```sh
   git clone https://github.com/BorisSterMeneer/FP_Vis.git
   cd FP_Vis
   ```

3. Create and activate a virtual environment:

   **Windows PowerShell**

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   **macOS/Linux**

   ```sh
   python3 -m venv .venv
   source .venv/bin/activate
   ```

4. Install dependencies and start the app:

   ```sh
   python -m pip install -r requirements.txt
   python app.py
   ```

   The app opens at <http://127.0.0.1:5000/>. It uses external Cesium and Plotly assets, so an internet connection is needed for the full visualization.

## Using the viewer

Drop or select a flight-plan file in Flight A. Add another in Flight B to compare them. The viewer accepts FIXM XML and FPL2012 files.

## Tests

With the virtual environment active, run:

```sh
python -m pytest -q
```

## Data note

The bundled flight plans and navigation data are test-only. This project is **not for operational use**.
