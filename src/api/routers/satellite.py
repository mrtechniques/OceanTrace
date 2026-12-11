"""
FastAPI router for Sentinel-1 satellite imagery discovery, catalog search, preview,
validation, and streaming product download (supporting simulation and live CDSE modes).
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from PIL import Image, ImageDraw

from src.api.config import REPO_ROOT
from src.detection.preprocessing.sar_validator import validate_sar_product
from src.simulation.models import Sentinel1Scene
from src.simulation.providers import ProviderConfigurationError, ProviderManager
from src.simulation.satellite import CopernicusAPIError, CopernicusCDSEProvider

router = APIRouter(prefix="/satellite", tags=["Satellite Imagery"])

_storage_dir = REPO_ROOT / "data" / "raw" / "sar"


def _get_sat_provider():
    try:
        return ProviderManager.get_instance(_storage_dir).get_satellite_provider()
    except ProviderConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


def _generate_synthetic_sar_preview(scene: Sentinel1Scene) -> bytes:
    """Generate a synthetic SAR preview chip (256x256) for simulator scenes."""
    im = Image.new("L", (256, 256), color=120)
    draw = ImageDraw.Draw(im)
    draw.ellipse([80, 80, 180, 160], fill=35)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


@router.get(
    "/scenes",
    response_model=List[Sentinel1Scene],
    summary="Search Sentinel-1 Satellite Scenes",
    description="Search satellite scenes by geographical bounding box and acquisition date range.",
)
async def search_scenes(
    min_lat: Optional[float] = Query(None, description="Southern bounding latitude"),
    min_lon: Optional[float] = Query(None, description="Western bounding longitude"),
    max_lat: Optional[float] = Query(None, description="Northern bounding latitude"),
    max_lon: Optional[float] = Query(None, description="Eastern bounding longitude"),
    start_date: Optional[str] = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(None, description="End date (YYYY-MM-DD)"),
) -> List[Sentinel1Scene]:
    provider = _get_sat_provider()
    if isinstance(provider, CopernicusCDSEProvider):
        try:
            return await run_in_threadpool(
                provider.search_scenes,
                min_lat=min_lat if min_lat is not None else 24.0,
                min_lon=min_lon if min_lon is not None else 56.0,
                max_lat=max_lat if max_lat is not None else 25.6,
                max_lon=max_lon if max_lon is not None else 58.2,
                start_date=start_date,
                end_date=end_date,
            )
        except CopernicusAPIError as exc:
            raise HTTPException(
                status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

    return provider.search_scenes(
        min_lat=min_lat,
        min_lon=min_lon,
        max_lat=max_lat,
        max_lon=max_lon,
        start_date=start_date,
        end_date=end_date,
    )


@router.get(
    "/scenes/{scene_id}",
    response_model=Sentinel1Scene,
    summary="Get Scene Metadata",
    description="Retrieve metadata for a specific Sentinel-1 scene by ID.",
)
async def get_scene_by_id(scene_id: str) -> Sentinel1Scene:
    provider = _get_sat_provider()
    if isinstance(provider, CopernicusCDSEProvider):
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Direct single-scene metadata lookup in live CDSE mode requires querying /api/satellite/scenes.",
        )
    scene = provider.get_scene_by_id(scene_id)
    if not scene:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Satellite scene '{scene_id}' not found.",
        )
    return scene


@router.get(
    "/scenes/{scene_id}/preview",
    summary="Get Scene Preview Image",
    description="Retrieve a 256x256 preview thumbnail for a simulator Sentinel-1 scene.",
)
async def get_scene_preview(scene_id: str):
    provider = _get_sat_provider()
    if isinstance(provider, CopernicusCDSEProvider):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quicklook preview not cached for live CDSE product; use /download to retrieve the product.",
        )
    scene = provider.get_scene_by_id(scene_id)
    if not scene:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Satellite scene '{scene_id}' not found.",
        )
    if scene.file_path and Path(scene.file_path).exists():
        return FileResponse(scene.file_path, media_type="image/png")

    png_bytes = _generate_synthetic_sar_preview(scene)
    return Response(content=png_bytes, media_type="image/png")


@router.get(
    "/scenes/{scene_id}/download",
    summary="Download Scene Product",
    description="Download the SAR scene file (streaming .zip from CDSE in live mode, or simulator sample).",
)
async def download_scene(scene_id: str):
    provider = _get_sat_provider()
    if isinstance(provider, CopernicusCDSEProvider):
        try:
            downloaded_path = await run_in_threadpool(provider.download_product, scene_id)
            validation = await run_in_threadpool(validate_sar_product, downloaded_path)
            return FileResponse(
                str(downloaded_path),
                media_type="application/zip",
                filename=downloaded_path.name,
                headers={
                    "X-OceanTrace-SAR-Format": validation.product_format,
                    "X-OceanTrace-SAR-Calibrated": str(validation.is_calibrated_sar).lower(),
                },
            )
        except CopernicusAPIError as exc:
            raise HTTPException(
                status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

    scene = provider.get_scene_by_id(scene_id)
    if not scene:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Satellite scene '{scene_id}' not found.",
        )
    if scene.file_path and Path(scene.file_path).exists():
        return FileResponse(
            scene.file_path,
            media_type="image/png",
            filename=f"{scene_id}.png",
        )

    target_path = _storage_dir / f"{scene_id}.png"
    if not target_path.exists():
        png_bytes = _generate_synthetic_sar_preview(scene)
        target_path.write_bytes(png_bytes)
        scene.file_path = str(target_path)

    return FileResponse(
        str(target_path),
        media_type="image/png",
        filename=f"{scene_id}.png",
    )
