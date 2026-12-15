"""Navdata loading: JSON files and OurAirports airports.csv.

Internally every name maps to a LIST of entries (names may occur several times).
In JSON a name may map to a single object or to a list of objects.
"""
import csv
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .errors import NavdataError
from .geo import FT_M, distance_m

_DUPLICATE_RADIUS_M = 500.0  # same name this close = same point listed in two files


@dataclass
class NavPoint:
    name: str
    type: str
    lat: float
    lon: float
    elev_m: Optional[float] = None


def _entry(name: str, raw: dict, source: str) -> NavPoint:
    try:
        lat, lon = float(raw["lat"]), float(raw["lon"])
    except (KeyError, TypeError, ValueError) as exc:
        raise NavdataError(f"{source}: point {name} has no valid lat/lon.") from exc
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise NavdataError(f"{source}: point {name} has coordinates out of range.")
    elev = None
    for key, factor in (("elev_m", 1.0), ("elevation_m", 1.0), ("elevation_ft", FT_M)):
        if raw.get(key) is not None:
            try:
                elev = float(raw[key]) * factor
            except (TypeError, ValueError) as exc:
                raise NavdataError(f"{source}: point {name} has invalid {key}.") from exc
            break
    return NavPoint(name=name, type=str(raw.get("type", "fix")), lat=lat, lon=lon, elev_m=elev)


class Navdata:
    def __init__(self) -> None:
        self.points: dict[str, list[NavPoint]] = {}
        self.airways: dict[str, list[str]] = {}
        self.procedures: dict[str, object] = {}
        self.sources: list[str] = []
        self.is_test = False

    def add_point(self, point: NavPoint) -> None:
        entries = self.points.setdefault(point.name, [])
        for existing in entries:
            if distance_m(existing.lat, existing.lon, point.lat, point.lon) < _DUPLICATE_RADIUS_M:
                if existing.elev_m is None:
                    existing.elev_m = point.elev_m
                return
        entries.append(point)

    def add_dict(self, data: dict, source: str = "<dict>") -> "Navdata":
        if not isinstance(data, dict) or not isinstance(data.get("points", {}), dict):
            raise NavdataError(f"{source}: expected an object with a 'points' object.")
        for name, value in data.get("points", {}).items():
            if isinstance(value, dict):
                value = [value]
            if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
                raise NavdataError(f"{source}: point {name} must be an object or a list of objects.")
            for item in value:
                self.add_point(_entry(name.upper(), item, source))
        for name, names in (data.get("airways") or {}).items():
            if not isinstance(names, list):
                raise NavdataError(f"{source}: airway {name} must be a list of point names.")
            self.airways.setdefault(name.upper(), [str(n).upper() for n in names])
        for name, value in (data.get("procedures") or {}).items():
            self.procedures.setdefault(name.upper(), value)
        self.sources.append(source)
        return self

    def add_json_file(self, path: Path | str) -> "Navdata":
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise NavdataError(f"Cannot read navdata file {path.name}: {exc}") from exc
        return self.add_dict(data, path.name)

    def add_ourairports_csv(self, source: Path | str | io.TextIOBase) -> "Navdata":
        label = "airports.csv"
        if isinstance(source, (str, Path)):
            label = Path(source).name
            try:
                handle: io.TextIOBase = open(source, encoding="utf-8-sig", newline="")
            except OSError as exc:
                raise NavdataError(f"Cannot read {label}: {exc}") from exc
        else:
            handle = source
        try:
            for row in csv.DictReader(handle):
                if row.get("type") == "closed":
                    continue
                try:
                    lat, lon = float(row["latitude_deg"]), float(row["longitude_deg"])
                except (KeyError, TypeError, ValueError):
                    continue
                elev = row.get("elevation_ft")
                elev_m = float(elev) * FT_M if elev not in (None, "") else None
                names = {(row.get(key) or "").strip().upper() for key in ("ident", "icao_code", "gps_code")}
                for name in filter(None, names):
                    self.add_point(NavPoint(name, "airport", lat, lon, elev_m))
        except (csv.Error, UnicodeDecodeError) as exc:
            raise NavdataError(f"Cannot parse {label}: {exc}") from exc
        finally:
            if isinstance(source, (str, Path)):
                handle.close()
        self.sources.append(label)
        return self

    def candidates(self, name: str) -> list[NavPoint]:
        return self.points.get(name.upper(), [])

    def lookup(self, name: str, near: tuple[float, float] | None = None) -> Optional[NavPoint]:
        """Entry for name; with several entries the one closest to `near` (else the first)."""
        entries = self.candidates(name)
        if not entries:
            return None
        if near is None or len(entries) == 1:
            return entries[0]
        return min(entries, key=lambda p: distance_m(near[0], near[1], p.lat, p.lon))


def default_navdata(base_dir: Path | str) -> Navdata:
    """Navdata from data/navdata/; only if that is empty fall back to testdata/navdata (flagged is_test)."""
    base = Path(base_dir)

    def load(folder: Path) -> Navdata:
        navdata = Navdata()
        for path in sorted(folder.glob("*.json")):
            navdata.add_json_file(path)
        for path in sorted(folder.glob("*.csv")):
            navdata.add_ourairports_csv(path)
        return navdata

    navdata = load(base / "data" / "navdata")
    if not navdata.sources:
        navdata = load(base / "testdata" / "navdata")
        navdata.is_test = bool(navdata.sources)
    return navdata
