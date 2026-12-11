"""
Inference and results retrieval routers for the OceanTrace API.
"""

from __future__ import annotations

import json
import logging
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from PIL import Image

from src.api.config import (
    ALLOWED_EXTENSIONS,
    DEFAULT_NORM_METHOD,
    DEFAULT_OVERLAP,
    DEFAULT_THRESHOLD,
    DEFAULT_TILE_SIZE,
    MAX_UPLOAD_SIZE_MB,
    RESULTS_DIR,
    UPLOAD_DIR,
)
from src.api.dependencies import ModelManager, get_model_manager
from src.api.schemas import (
    CentroidCoordinates,
    GeospatialMetadata,
    PolygonRegionMetrics,
    PostprocessingStats,
    PredictionUrls,
    PredictResponse,
)
from src.detection.postprocessing import postprocess_prediction
from src.detection.preprocessing.loader import load_image
from src.detection.preprocessing.model_compatibility import (
    ModelCompatibilityError,
    verify_model_compatibility,
)
from src.detection.segmentation.predict import predict_oil_spill
from src.detection.utils.visualization import (
    create_prediction_figure,
    save_prediction_visualization,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Inference"])


def _build_urls(prediction_id: str) -> PredictionUrls:
    """Generate canonical endpoint URLs for prediction assets."""
    return PredictionUrls(
        original_image_url=f"/api/results/{prediction_id}/original",
        mask_url=f"/api/results/{prediction_id}/mask",
        cleaned_mask_url=f"/api/results/{prediction_id}/cleaned-mask",
        overlay_url=f"/api/results/{prediction_id}/overlay",
        details_url=f"/api/results/{prediction_id}",
    )


@router.post(
    "/predict",
    response_model=PredictResponse,
    status_code=status.HTTP_200_OK,
    summary="Execute Oil Spill Segmentation",
    description="Upload a satellite SAR scene or optical image (PNG, JPG, GeoTIFF) for neural network inference.",
)
async def predict_spill_endpoint(
    file: UploadFile = File(..., description="Image file (PNG, JPG, JPEG, GeoTIFF)"),
    threshold: float = Form(DEFAULT_THRESHOLD, description="Confidence threshold [0.0 - 1.0]"),
    norm_method: str = Form(DEFAULT_NORM_METHOD, description="Normalization method ('percentile', 'minmax', 'imagenet', 'zscore', 'none')"),
    tile_size: int = Form(DEFAULT_TILE_SIZE, description="Tile patch size for large satellite imagery"),
    overlap: int = Form(DEFAULT_OVERLAP, description="Tile overlap in pixels for seamless boundary blending"),
    min_component_pixels: int = Form(25, description="Minimum connected component size (pixels) during mask cleanup"),
    manager: ModelManager = Depends(get_model_manager),
) -> PredictResponse:
    """Accept an uploaded image, run ResNet34 U-Net inference, and persist prediction assets."""
    filename = file.filename or "uploaded_image.png"
    suffix = Path(filename).suffix.lower()

    # 1. Validate file format
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unsupported file format '{suffix}'. "
                f"Allowed formats are: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
            ),
        )

    # 2. Validate threshold bounds
    if not (0.0 <= threshold <= 1.0):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Threshold must be between 0.0 and 1.0; received {threshold}",
        )

    prediction_id = uuid.uuid4().hex
    upload_path = UPLOAD_DIR / f"{prediction_id}_{filename}"
    pred_dir = RESULTS_DIR / prediction_id
    pred_dir.mkdir(parents=True, exist_ok=True)

    # 3. Stream upload to disk while enforcing max file size
    bytes_read = 0
    max_bytes = MAX_UPLOAD_SIZE_MB * 1024 * 1024
    try:
        with open(upload_path, "wb") as buffer:
            while chunk := await file.read(1024 * 1024):  # 1MB chunks
                bytes_read += len(chunk)
                if bytes_read > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"File exceeds maximum upload size of {MAX_UPLOAD_SIZE_MB}MB",
                    )
                buffer.write(chunk)
    except Exception as exc:
        if upload_path.exists():
            upload_path.unlink()
        if isinstance(exc, HTTPException):
            raise exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to save uploaded file: {str(exc)}",
        )

    # 4. Verify model input compatibility before running inference
    try:
        raw_img, raw_meta = load_image(upload_path)
        compat_report = verify_model_compatibility(
            raw_img,
            metadata=raw_meta,
            norm_method=norm_method,
            require_georeferenced=False,
        )
    except ModelCompatibilityError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Model input compatibility check failed: {exc}",
        ) from exc
    except Exception as exc:
        logger.exception("Failed to inspect uploaded image %s", filename)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid or unreadable image file: {exc}",
        ) from exc

    # 5. Run inference using pre-loaded model
    try:
        model = manager.get_model()
        res = predict_oil_spill(
            image_input=upload_path,
            model=model,
            threshold=threshold,
            norm_method=norm_method,
            tile_size=tile_size,
            overlap=overlap,
        )
        res.metadata["compatibility_warnings"] = compat_report.warnings
    except Exception as exc:
        logger.exception("Inference failed for upload %s", filename)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Inference pipeline execution error: {str(exc)}",
        )

    # 5. Run geospatial postprocessing (morphological cleanup + CRS-aware polygons)
    post_res = postprocess_prediction(
        binary_mask=res.binary_mask,
        probability_map=res.probability_map,
        crs=res.metadata.get("crs"),
        transform=res.metadata.get("transform"),
        min_component_pixels=min_component_pixels,
    )
    cleaned_mask = post_res.refinement.cleaned_mask
    geo_analysis = post_res.geospatial

    # 6. Persist prediction artifacts to disk
    original_path = pred_dir / "original.png"
    mask_path = pred_dir / "mask.png"
    cleaned_mask_path = pred_dir / "cleaned_mask.png"
    overlay_path = pred_dir / "overlay.png"
    details_path = pred_dir / "results.json"

    # Save original display image
    Image.fromarray(res.original_image).save(original_path)

    # Save raw and cleaned binary segmentation masks (0 / 255 PNG)
    Image.fromarray((res.binary_mask * 255).astype("uint8")).save(mask_path)
    Image.fromarray((cleaned_mask * 255).astype("uint8")).save(cleaned_mask_path)

    # Save 3-panel detection overlay visualization using cleaned mask
    fig = create_prediction_figure(
        original_image=res.original_image,
        probability_map=res.probability_map,
        binary_mask=cleaned_mask,
        metadata=res.metadata,
    )
    save_prediction_visualization(fig, overlay_path)

    # Extract geospatial metadata if present
    geo_meta = GeospatialMetadata(
        is_geotiff=bool(res.metadata.get("is_geotiff", False)),
        crs=res.metadata.get("crs"),
        transform=res.metadata.get("transform"),
        bounds=res.metadata.get("bounds"),
        nodata=res.metadata.get("nodata"),
    )

    created_iso = datetime.now(timezone.utc).isoformat()
    urls = _build_urls(prediction_id)

    # Calculate confidence if spill is detected (mean probability on positive pixels)
    mean_spill_prob = (
        float(res.probability_map[res.binary_mask > 0].mean())
        if res.spill_detected and np.any(res.binary_mask > 0)
        else None
    )

    inference_ms = float(res.metadata.get("inference_time_ms", 0.0))
    total_ms = float(res.metadata.get("total_time_ms", 0.0))

    response = PredictResponse(
        prediction_id=prediction_id,
        status="completed",
        file_name=filename,
        input_dimensions=list(res.metadata.get("input_dimensions", [0, 0])),
        spill_detected=res.spill_detected,
        spill_pixel_count=res.spill_pixel_count,
        spill_coverage_percentage=res.metadata.get("spill_coverage_percentage", 0.0),
        confidence=round(mean_spill_prob, 4) if mean_spill_prob is not None else None,
        threshold_applied=threshold,
        norm_method=norm_method,
        tiled_inference=bool(res.metadata.get("tiled_inference", False)),
        inference_time_ms=inference_ms,
        processing_time_ms=total_ms,
        total_time_ms=total_ms,
        prob_min=res.metadata.get("prob_min", 0.0),
        prob_max=res.metadata.get("prob_max", 0.0),
        prob_mean=res.metadata.get("prob_mean", 0.0),
        geospatial=geo_meta,
        geospatial_measurements_available=geo_analysis.geospatial_measurements_available,
        geospatial_unavailable_reason=geo_analysis.unavailable_reason,
        polygon_count=geo_analysis.polygon_count,
        spill_area_m2=geo_analysis.total_area_m2,
        spill_area_hectares=geo_analysis.total_area_hectares,
        spill_perimeter_m=geo_analysis.total_perimeter_m,
        centroid=(
            CentroidCoordinates(**geo_analysis.centroid)
            if geo_analysis.centroid
            else None
        ),
        geographic_bounding_box=geo_analysis.bounding_box,
        individual_polygons=[
            PolygonRegionMetrics(**p) for p in geo_analysis.individual_polygons
        ],
        geojson=geo_analysis.geojson,
        postprocessing_stats=PostprocessingStats(
            raw_pixel_count=post_res.refinement.raw_pixel_count,
            cleaned_pixel_count=post_res.refinement.cleaned_pixel_count,
            retained_components=post_res.refinement.retained_components,
            removed_components=post_res.refinement.removed_components,
            min_component_pixels=min_component_pixels,
        ),
        urls=urls,
        original_image_url=urls.original_image_url,
        mask_url=urls.mask_url,
        cleaned_mask_url=urls.cleaned_mask_url,
        overlay_url=urls.overlay_url,
        created_at=created_iso,
    )

    # Save complete JSON result
    with open(details_path, "w", encoding="utf-8") as f:
        f.write(response.model_dump_json(indent=2))

    return response


@router.get(
    "/results/{prediction_id}",
    response_model=PredictResponse,
    summary="Retrieve Prediction Metadata",
    description="Retrieve the complete prediction metadata and summary metrics for a past inference task.",
)
def get_prediction_result(prediction_id: str) -> PredictResponse:
    """Load and return serialized prediction metadata by ID."""
    details_path = RESULTS_DIR / prediction_id / "results.json"
    if not details_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Prediction result '{prediction_id}' was not found.",
        )

    try:
        with open(details_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return PredictResponse(**data)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read result data: {str(exc)}",
        )


@router.get(
    "/results/{prediction_id}/original",
    summary="Get Displayable Original Image",
    response_class=FileResponse,
)
def get_original_image(prediction_id: str) -> FileResponse:
    """Download or display the original uploaded image."""
    file_path = RESULTS_DIR / prediction_id / "original.png"
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Original image not found.")
    return FileResponse(file_path, media_type="image/png")


@router.get(
    "/results/{prediction_id}/mask",
    summary="Get Binary Spill Mask",
    response_class=FileResponse,
)
def get_binary_mask(prediction_id: str) -> FileResponse:
    """Download the predicted binary oil spill mask as a PNG."""
    file_path = RESULTS_DIR / prediction_id / "mask.png"
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Spill mask not found.")
    return FileResponse(file_path, media_type="image/png")


@router.get(
    "/results/{prediction_id}/cleaned-mask",
    summary="Get Postprocessed Binary Spill Mask",
    response_class=FileResponse,
)
def get_cleaned_binary_mask(prediction_id: str) -> FileResponse:
    """Download the morphologically cleaned binary oil spill mask as a PNG."""
    file_path = RESULTS_DIR / prediction_id / "cleaned_mask.png"
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cleaned spill mask not found.")
    return FileResponse(file_path, media_type="image/png")


@router.get(
    "/results/{prediction_id}/overlay",
    summary="Get 3-Panel Overlay Visualization",
    response_class=FileResponse,
)
def get_overlay_image(prediction_id: str) -> FileResponse:
    """Download the 3-panel visualization figure."""
    file_path = RESULTS_DIR / prediction_id / "overlay.png"
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Overlay visualization not found.")
    return FileResponse(file_path, media_type="image/png")
