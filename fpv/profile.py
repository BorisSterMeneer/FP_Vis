"""Estimated vertical profile and times for FPL2012 models.

FPL2012 only gives cruise levels, so everything computed here is an ESTIMATE and is flagged:
alt_is_estimated / time_is_estimated, inserted TOC/TOD points have source "estimated" and filed=False.

Model (kept simple on purpose):
- Distances are great-circle legs between resolved points (a gap is bridged by a direct line, with a warning).
- Climb and descent use constant gradients; the profile is min(climb envelope, descent envelope), so a route
  that is too short peaks where climb and descent meet.
- Per-segment levels: a change on a route point (Item 15 "POINT/N0420F310") applies from that point on.
- One filed TAS per speed group (no wind). Mach is converted to TAS with ISA at the level of the group.
- Times: EOBT + taxi time, then time along the vertical profile: 250 kt (IAS ~ TAS approximation) below FL100,
  the filed TAS above (a filed TAS below 250 kt is kept). Without an estimated profile the filed TAS is used throughout.
- Estimated TOC/TOD/LEVEL_OFF go into RoutePoint.estimated_properties, never into RoutePoint.properties.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta
from math import isfinite, sqrt
from typing import Optional

from .geo import FT_M, KT_MPS, NM_M, distance_m, intermediate_point
from .model import FlightModel, RoutePoint

_ISA_T0_K = 288.15
_ISA_A0_KT = 661.47
_TROPOPAUSE_M = 11000.0
_SAME_STATION_M = 50.0     # an estimated vertex this close to a route point tags that point instead
_FLAT = 1e-6               # |slope| below this counts as level flight
LOW_LEVEL_SPEED_MPS = 250 * KT_MPS
LOW_LEVEL_CEILING_M = 10000 * FT_M     # FL100


@dataclass(frozen=True)
class ProfileConfig:
    climb_ft_per_nm: float = 400.0
    descent_ft_per_nm: float = 318.0     # 3:1 rule
    taxi_s: int = 600

    def __post_init__(self) -> None:
        values = (self.climb_ft_per_nm, self.descent_ft_per_nm, self.taxi_s)
        if not all(isfinite(v) for v in values) or self.climb_ft_per_nm <= 0 or self.descent_ft_per_nm <= 0 \
                or self.taxi_s < 0:
            raise ValueError("Gradients must be positive and the taxi time must not be negative.")

    @property
    def climb(self) -> float:
        """Climb gradient in m per m."""
        return self.climb_ft_per_nm * FT_M / NM_M

    @property
    def descent(self) -> float:
        return self.descent_ft_per_nm * FT_M / NM_M


def isa_temperature_k(h_m: float) -> float:
    return _ISA_T0_K - 0.0065 * h_m if h_m <= _TROPOPAUSE_M else 216.65


def mach_to_tas_mps(mach: float, level_m: float) -> float:
    """TAS for a Mach number at a level, ISA: a = 661.47 kt * sqrt(T / 288.15)."""
    speed_of_sound_kt = _ISA_A0_KT * sqrt(isa_temperature_k(level_m) / _ISA_T0_K)
    return mach * speed_of_sound_kt * KT_MPS


def _tas_mps(speed_mps: Optional[float], mach: Optional[float], level_m: Optional[float]) -> Optional[float]:
    if speed_mps is not None:
        return speed_mps
    if mach is not None and level_m is not None:
        return mach_to_tas_mps(mach, level_m)
    return None


def _interpolate(vertices: list[tuple[float, float]], s: float) -> float:
    if s <= vertices[0][0]:
        return vertices[0][1]
    for (s0, a0), (s1, a1) in zip(vertices, vertices[1:]):
        if s <= s1:
            return a0 if s1 == s0 else a0 + (a1 - a0) * (s - s0) / (s1 - s0)
    return vertices[-1][1]


def _sign(slope: float) -> int:
    return 0 if abs(slope) < _FLAT else (1 if slope > 0 else -1)


def _dedupe(vertices: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Drop vertices at (almost) the same station, keeping the last, so every slope is well defined."""
    result: list[tuple[float, float]] = []
    for vertex in vertices:
        if result and vertex[0] - result[-1][0] < 1e-6:
            result[-1] = vertex
        else:
            result.append(vertex)
    return result


def _travel_time_s(vertices: Optional[list[tuple[float, float]]], s0: float, s1: float, tas: float) -> float:
    """Seconds to fly from station s0 to s1: 250 kt below FL100 on the profile, the filed TAS above."""
    if s1 <= s0:
        return 0.0
    if vertices is None:
        return (s1 - s0) / tas
    low = min(tas, LOW_LEVEL_SPEED_MPS)
    cuts = {s0, s1}
    for s, _ in vertices:
        if s0 < s < s1:
            cuts.add(s)
    for (sa, a), (sb, b) in zip(vertices, vertices[1:]):
        if (a - LOW_LEVEL_CEILING_M) * (b - LOW_LEVEL_CEILING_M) < 0:
            s = sa + (sb - sa) * (LOW_LEVEL_CEILING_M - a) / (b - a)
            if s0 < s < s1:
                cuts.add(s)
    ordered = sorted(cuts)
    return sum(
        (end - start) / (low if _interpolate(vertices, (start + end) / 2) < LOW_LEVEL_CEILING_M else tas)
        for start, end in zip(ordered, ordered[1:])
    )


def _forward_profile(
    stations: list[tuple[float, float]], start_alt: float, climb: float, descent: float
) -> list[tuple[float, float]]:
    """Breakpoints (s, alt) of the profile that only follows the level targets.

    stations: (s of resolved point k, target level leaving it); the last station only ends the last leg.
    """
    current = start_alt
    vertices = [(stations[0][0], current)]
    for (s0, target), (s1, _) in zip(stations, stations[1:]):
        length = s1 - s0
        slope = climb if target > current else -descent
        if current != target:
            needed = abs(target - current) / abs(slope)
            if needed <= length:
                vertices.append((s0 + needed, target))
                current = target
            else:
                current += slope * length
        vertices.append((s1, current))
    return vertices


def _envelope(
    forward: list[tuple[float, float]], total: float, end_alt: float, descent: float
) -> list[tuple[float, float]]:
    """min(forward profile, descent line to the destination) with the crossing points added."""

    def limit(s: float) -> float:
        return end_alt + descent * (total - s)

    positions = {s for s, _ in forward}
    for (s0, a0), (s1, a1) in zip(forward, forward[1:]):
        d0, d1 = a0 - limit(s0), a1 - limit(s1)
        if d0 * d1 < 0:
            positions.add(s0 + (s1 - s0) * d0 / (d0 - d1))
    return [(s, min(_interpolate(forward, s), limit(s))) for s in sorted(positions)]


def estimate_profile(model: FlightModel, config: ProfileConfig | None = None) -> FlightModel:
    """Return a copy of an FPL2012 model with estimated altitudes, along-route distances, times and TOC/TOD."""
    if model.source_format != "FPL2012":
        raise ValueError("Profile estimation is only for FPL2012 models; FIXM carries its own trajectory.")
    config = config or ProfileConfig()
    result = deepcopy(model)
    points = result.points
    warnings = result.warnings
    for p in points:
        p.alt_is_estimated = True
        p.time_is_estimated = True

    resolved = [i for i, p in enumerate(points) if p.resolved and p.lat is not None]
    if len(resolved) < 2:
        warnings.append("Profile and times not estimated: fewer than two resolved route points.")
        return result
    if not points[0].resolved:
        warnings.append("Departure position unknown: the estimate starts at the first resolved point.")
    if any(not p.resolved for p in points[resolved[0]:resolved[-1]]):
        warnings.append("Unresolved points: distances, times and altitudes bridge the gap with a direct line.")

    # along-route distance of the resolved points
    along: dict[int, float] = {}
    total = 0.0
    for n, i in enumerate(resolved):
        if n:
            q, p = points[resolved[n - 1]], points[i]
            total += distance_m(q.lat, q.lon, p.lat, p.lon)
        along[i] = total
        points[i].along_route_m = total

    # level / speed in effect when leaving each resolved point
    level = result.cruise.level_m
    speed_mps, mach = result.cruise.speed_mps, result.cruise.speed_mach
    state: dict[int, tuple[Optional[float], Optional[float]]] = {}
    for i, p in enumerate(points):
        if p.change:
            if p.change.get("level_m") is not None:
                level = p.change["level_m"]
            if "speed_mps" in p.change:
                speed_mps, mach = p.change["speed_mps"], None
            elif "speed_mach" in p.change:
                speed_mps, mach = None, p.change["speed_mach"]
        if i in along:
            state[i] = (level, _tas_mps(speed_mps, mach, level))

    # vertical profile
    departure, destination = result.departure, result.destination
    start_alt = departure.elev_m if departure.elev_m is not None else 0.0
    if departure.elev_m is None and points[0].role == "departure":
        warnings.append(f"Elevation of {departure.aerodrome} unknown: 0 m assumed.")
    vertical = result.cruise.level_m is not None
    profile_vertices: Optional[list[tuple[float, float]]] = None
    extra: dict[int, list[tuple[float, float, list[str]]]] = {}   # leg start index -> [(s, alt, properties)]
    if not vertical:
        warnings.append("No cruise level (VFR or missing): altitudes not estimated.")
    else:
        end_alt = destination.elev_m if destination.elev_m is not None else 0.0
        if not result.truncated and destination.elev_m is None and points[-1].role == "destination":
            warnings.append(f"Elevation of {destination.aerodrome} unknown: 0 m assumed.")
        stations = [(along[i], state[i][0]) for i in resolved]
        forward = _forward_profile(stations, start_alt, config.climb, config.descent)
        if result.truncated:
            vertices = _dedupe(forward)
            warnings.append("Route truncated (T): no descent estimated.")
        else:
            vertices = _dedupe(_envelope(forward, total, end_alt, config.descent))
            vertices[0] = (vertices[0][0], start_alt)
            vertices[-1] = (vertices[-1][0], end_alt)
        profile_vertices = vertices
        for i in resolved:
            points[i].alt_m = _interpolate(vertices, along[i])
        if points[resolved[0]].role == "departure" and departure.elev_m is not None:
            points[resolved[0]].alt_is_estimated = False
        if points[resolved[-1]].role == "destination" and destination.elev_m is not None:
            points[resolved[-1]].alt_is_estimated = False

        slopes = [
            (a1 - a0) / (s1 - s0)
            for (s0, a0), (s1, a1) in zip(vertices, vertices[1:])
        ]
        tags = {(1, 0): ["TOP_OF_CLIMB"], (1, -1): ["TOP_OF_CLIMB", "TOP_OF_DESCENT"],
                (0, -1): ["TOP_OF_DESCENT"], (-1, 0): ["LEVEL_OFF"]}
        for n in range(1, len(vertices) - 1):
            properties = tags.get((_sign(slopes[n - 1]), _sign(slopes[n])))
            if not properties:
                continue
            s, alt = vertices[n]
            near = next((i for i in resolved if abs(along[i] - s) < _SAME_STATION_M), None)
            if near is not None:
                points[near].estimated_properties = [*points[near].estimated_properties, *properties]
                continue
            leg = max(k for k, i in enumerate(resolved) if along[i] < s)
            start, end = resolved[leg], resolved[leg + 1]
            if end - start > 1:
                warnings.append(f"{'/'.join(properties)} falls inside a gap and is not placed.")
                continue
            extra.setdefault(start, []).append((s, alt, properties))

    # insert the estimated points
    inserted: dict[int, list[RoutePoint]] = {}
    for start, entries in extra.items():
        end = start + 1
        a, b = points[start], points[end]
        leg_length = along[end] - along[start]
        for s, alt, properties in sorted(entries):
            lat, lon = intermediate_point(a.lat, a.lon, b.lat, b.lon, (s - along[start]) / leg_length)
            inserted.setdefault(start, []).append(RoutePoint(
                name=None, kind="trajectory_point", lat=lat, lon=lon, alt_m=alt, alt_is_estimated=True,
                time_is_estimated=True, along_route_m=s, segment_to_next=dict(a.segment_to_next),
                properties=[], estimated_properties=properties, resolved=True, source="estimated", filed=False,
            ))

    # times
    t0 = result.departure.eobt
    estimated_times = t0 is not None
    if t0 is None:
        warnings.append("No EOBT date (DOF/): times not estimated.")
    elif any(state[i][1] is None for i in resolved[:-1]):
        estimated_times = False
        warnings.append("No usable cruise speed: times not estimated.")
    if estimated_times:
        clock = t0 + timedelta(seconds=config.taxi_s)
        points[resolved[0]].time_utc = clock
        for n, i in enumerate(resolved[1:], start=1):
            previous = resolved[n - 1]
            tas = state[previous][1]
            for extra_point in inserted.get(previous, []):
                extra_point.time_utc = points[previous].time_utc + timedelta(
                    seconds=_travel_time_s(profile_vertices, along[previous], extra_point.along_route_m, tas)
                )
            points[i].time_utc = points[previous].time_utc + timedelta(
                seconds=_travel_time_s(profile_vertices, along[previous], along[i], tas)
            )

    merged: list[RoutePoint] = []
    for i, p in enumerate(points):
        merged.append(p)
        merged.extend(inserted.get(i, []))
    result.points = merged
    warnings.append(
        f"Vertical profile and times are ESTIMATED: climb {config.climb_ft_per_nm:g} ft/NM, descent "
        f"{config.descent_ft_per_nm:g} ft/NM, taxi {config.taxi_s / 60:g} min, 250 kt below FL100 and the filed "
        f"TAS above, no wind."
    )
    return result
