"""
FastAPI router for forensic drift analysis.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from src.simulation.forensics import ForensicDriftEngine, ForensicDriftResponse

router = APIRouter(prefix="/forensics", tags=["Forensic Drift Analysis"])

_drift_engine = ForensicDriftEngine()


class ForensicAnalyzeRequest(BaseModel):
    spill_latitude: Optional[float] = Field(None, ge=-90.0, le=90.0)
    spill_longitude: Optional[float] = Field(None, ge=-180.0, le=180.0)
    detection_timestamp_utc: Optional[str] = Field(None, description="ISO 8601 UTC timestamp")
    spill_area_m2: Optional[float] = Field(None, ge=0.0)
    georeferenced: bool = Field(True, description="False if source image lacks CRS/coordinates")
    hindcast_hours: int = Field(14, ge=2, le=72)


@router.post(
    "/analyze",
    response_model=ForensicDriftResponse,
    summary="Analyze Spill Drift Trajectory",
    description=(
        "Generate simulated backward drift trajectory estimates from georeferenced spill coordinates. "
        "Explicitly reports when live metocean data (CMEMS/ERA5) or OpenDrift hindcasting are unavailable."
    ),
)
async def analyze_drift(req: ForensicAnalyzeRequest) -> ForensicDriftResponse:
    return _drift_engine.analyze(
        spill_latitude=req.spill_latitude,
        spill_longitude=req.spill_longitude,
        detection_timestamp_utc=req.detection_timestamp_utc,
        spill_area_m2=req.spill_area_m2,
        georeferenced=req.georeferenced,
        hindcast_hours=req.hindcast_hours,
    )
