from math import asin, atan2, cos, degrees, radians, sin, sqrt

EARTH_RADIUS_M = 6371008.8
NM_M = 1852.0
FT_M = 0.3048
KT_MPS = NM_M / 3600.0


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine)."""
    p1, p2 = radians(lat1), radians(lat2)
    a = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(min(1.0, sqrt(a)))


def intermediate_point(lat1: float, lon1: float, lat2: float, lon2: float, fraction: float) -> tuple[float, float]:
    """Point at `fraction` (0..1) along the great circle from point 1 to point 2."""
    delta = distance_m(lat1, lon1, lat2, lon2) / EARTH_RADIUS_M
    if delta == 0:
        return lat1, lon1
    a = sin((1 - fraction) * delta) / sin(delta)
    b = sin(fraction * delta) / sin(delta)
    p1, l1, p2, l2 = radians(lat1), radians(lon1), radians(lat2), radians(lon2)
    x = a * cos(p1) * cos(l1) + b * cos(p2) * cos(l2)
    y = a * cos(p1) * sin(l1) + b * cos(p2) * sin(l2)
    z = a * sin(p1) + b * sin(p2)
    return degrees(atan2(z, sqrt(x * x + y * y))), degrees(atan2(y, x))


def destination_point(lat: float, lon: float, bearing_deg: float, dist_m: float) -> tuple[float, float]:
    """Point reached from (lat, lon) along a great circle with the given initial true bearing."""
    d = dist_m / EARTH_RADIUS_M
    p1, l1, theta = radians(lat), radians(lon), radians(bearing_deg)
    p2 = asin(sin(p1) * cos(d) + cos(p1) * sin(d) * cos(theta))
    l2 = l1 + atan2(sin(theta) * sin(d) * cos(p1), cos(d) - sin(p1) * sin(p2))
    return degrees(p2), (degrees(l2) + 540.0) % 360.0 - 180.0
