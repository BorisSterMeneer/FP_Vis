"""Total flight times of a model, side by side: estimated, filed EET and (FIXM) trajectory time."""
from typing import Optional

from .model import FlightModel


def flight_timing(model: FlightModel) -> dict[str, Optional[int]]:
    """Seconds, or None when unknown.

    estimated_total_s: FPL2012 only, first to last point of the estimated profile (airborne time, excl. taxi).
    filed_eet_s:       Item 16 / totalEstimatedElapsedTime as filed.
    trajectory_s:      FIXM only, first to last point time of the filed 4D trajectory.
    """
    timed = [p.time_utc for p in model.points if p.time_utc is not None]
    span = round((timed[-1] - timed[0]).total_seconds()) if len(timed) >= 2 else None
    return {
        "estimated_total_s": span if model.source_format == "FPL2012" else None,
        "filed_eet_s": model.total_eet_s,
        "trajectory_s": span if model.source_format == "FIXM" else None,
    }
