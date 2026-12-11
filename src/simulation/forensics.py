"""
Forensic Drift Analysis Engine for OceanTrace.
Generates simulated backward trajectory estimates from detected spill coordinates
and explicitly reports when real metocean/hydrodynamic models (OpenDrift, CMEMS, ERA5)
are unavailable.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from pydantic import BaseModel, Field


class DriftTimestep(BaseModel):
    step_hours: int
    label: str
    timestamp_utc: str
    latitude: float
    longitude: float
    estimated_area_km2: Optional[float] = None
    uncertainty_radius_m: float


class ForensicDriftResponse(BaseModel):
    drift_available: bool
    is_simulated: bool = True
    simulation_disclaimer: str = (
        "Simulated backward trajectory estimate for investigative visualization only. "
        "Not a scientifically validated OpenDrift, CMEMS, or ERA5 hydrodynamic hindcast."
    )
    environmental_data_available: bool = False
    environmental_unavailable_reason: str = (
        "Live CMEMS ocean current and ERA5 surface wind feeds are not connected."
    )
    estimated_movement_direction_deg: Optional[float] = None
    estimated_drift_speed_knots: Optional[float] = None
    estimated_origin_lat: Optional[float] = None
    estimated_origin_lon: Optional[float] = None
    hindcast_duration_hours: int = 14
    timesteps: List[DriftTimestep] = Field(default_factory=list)
    unavailable_reason: Optional[str] = None


def _parse_utc(ts: Optional[str]) -> datetime:
    if not ts:
        return datetime.now(timezone.utc)
    try:
        clean = ts.replace("Z", "+00:00")
        if " " in clean and "T" not in clean:
            clean = clean.replace(" ", "T")
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return datetime.now(timezone.utc)


class ForensicDriftEngine:
    """Computes simulated backward drift trajectories when georeferenced coordinates exist."""

    def analyze(
        self,
        spill_latitude: Optional[float],
        spill_longitude: Optional[float],
        detection_timestamp_utc: Optional[str] = None,
        spill_area_m2: Optional[float] = None,
        georeferenced: bool = True,
        hindcast_hours: int = 14,
    ) -> ForensicDriftResponse:
        if not georeferenced or spill_latitude is None or spill_longitude is None:
            return ForensicDriftResponse(
                drift_available=False,
                is_simulated=True,
                environmental_data_available=False,
                hindcast_duration_hours=hindcast_hours,
                timesteps=[],
                unavailable_reason=(
                    "Georeferenced spill coordinates (latitude/longitude) are unavailable "
                    "for this input. Drift trajectory estimation requires a georeferenced scene."
                ),
            )

        t0 = _parse_utc(detection_timestamp_utc)
        area_km2 = round(spill_area_m2 / 1_000_000.0, 4) if spill_area_m2 is not None else None

        # Simulated backward drift vector (e.g., slick drifted SE at ~1.2 kn, so backward is NW ~315 deg)
        forward_dir_deg = 132.0
        drift_speed_kn = 1.2
        # ~0.015 deg/hr displacement approximation for visualization
        dlat_per_hr = -0.017
        dlon_per_hr = -0.020

        timesteps: List[DriftTimestep] = []
        steps = list(range(0, -(hindcast_hours + 1), -2))
        for idx, h in enumerate(steps):
            dt_step = t0 + timedelta(hours=h)
            lat = round(spill_latitude + (abs(h) * dlat_per_hr), 6)
            lon = round(spill_longitude + (abs(h) * dlon_per_hr), 6)
            # Clamp valid geographic bounds
            lat = max(-90.0, min(90.0, lat))
            lon = max(-180.0, min(180.0, lon))

            if h == 0:
                label = "T-0h (Satellite Detection)"
            elif h == -hindcast_hours:
                label = f"T{h}h (Simulated Origin Window)"
            else:
                label = f"T{h}h (Simulated Backtrack)"

            step_area = (
                round(max(0.01, area_km2 * (1.0 - 0.04 * abs(h))), 4)
                if area_km2 is not None
                else None
            )
            radius_m = max(400.0, 2400.0 - abs(h) * 130.0)

            timesteps.append(
                DriftTimestep(
                    step_hours=h,
                    label=label,
                    timestamp_utc=dt_step.isoformat(),
                    latitude=lat,
                    longitude=lon,
                    estimated_area_km2=step_area,
                    uncertainty_radius_m=radius_m,
                )
            )

        origin_step = timesteps[-1]
        return ForensicDriftResponse(
            drift_available=True,
            is_simulated=True,
            environmental_data_available=False,
            estimated_movement_direction_deg=forward_dir_deg,
            estimated_drift_speed_knots=drift_speed_kn,
            estimated_origin_lat=origin_step.latitude,
            estimated_origin_lon=origin_step.longitude,
            hindcast_duration_hours=hindcast_hours,
            timesteps=timesteps,
        )
