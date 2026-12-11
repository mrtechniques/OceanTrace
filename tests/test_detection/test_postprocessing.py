"""
Automated tests for OceanTrace Phase 3: Geospatial Postprocessing Engine.
Covers morphological mask cleanup, small component filtering/preservation,
polygon extraction, GeoJSON validity, CRS transformations, geodesic metrics,
unreferenced image handling, and FastAPI /api/predict integration.
"""

from __future__ import annotations

import io
import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from PIL import Image
from rasterio.transform import from_origin
from shapely.geometry import shape

from src.api.main import app
from src.detection.postprocessing import (
    clean_binary_mask,
    extract_geospatial_features,
    postprocess_prediction,
)

client = TestClient(app)


def test_mask_cleanup_and_small_component_removal():
    """Verify morphological opening/closing and removal of tiny noise components."""
    mask = np.zeros((100, 100), dtype=np.uint8)
    # Main spill slick (20x20 = 400 px) with a 1px internal hole
    mask[20:40, 20:40] = 1
    mask[30, 30] = 0
    # Isolated 2x2 speckle noise (4 px)
    mask[5:7, 5:7] = 1
    # Isolated 3x3 low-confidence noise (9 px < min 25)
    mask[80:83, 80:83] = 1

    res = clean_binary_mask(
        mask,
        min_component_pixels=25,
        opening_kernel_size=3,
        closing_kernel_size=5,
    )

    assert res.cleaned_mask.dtype == np.uint8
    assert res.retained_components == 1
    assert res.cleaned_mask[30, 30] == 1  # Internal hole closed
    assert res.cleaned_mask[5:7, 5:7].sum() == 0  # Speckle removed
    assert res.cleaned_mask[80:83, 80:83].sum() == 0  # Small noise removed


def test_preserve_genuine_high_confidence_small_spill():
    """Verify high-confidence compact spills are NOT silently erased."""
    mask = np.zeros((64, 64), dtype=np.uint8)
    prob = np.zeros((64, 64), dtype=np.float32)

    # Small compact spill (3x4 = 12 px < min_component_pixels=25) but high confidence (0.92)
    mask[10:13, 10:14] = 1
    prob[10:13, 10:14] = 0.92

    # Low-confidence clutter (3x4 = 12 px, prob 0.52)
    mask[45:48, 45:49] = 1
    prob[45:48, 45:49] = 0.52

    res = clean_binary_mask(
        mask,
        min_component_pixels=25,
        opening_kernel_size=3,
        closing_kernel_size=3,
        probability_map=prob,
        high_confidence_threshold=0.75,
        high_confidence_min_pixels=8,
    )

    assert res.retained_components == 1
    assert res.cleaned_mask[10:13, 10:14].sum() >= 10
    assert res.cleaned_mask[45:48, 45:49].sum() == 0


def test_polygon_extraction_multiple_disconnected_regions_and_utm_crs():
    """
    Verify polygon extraction, GeoJSON validity, CRS reprojection (UTM 40N -> WGS84),
    and geodesic area/perimeter accuracy for multiple disconnected regions.
    """
    # 10m x 10m pixel spacing in UTM Zone 40N (Gulf of Oman ~ 57.2°E, 24.8°N)
    transform = from_origin(520000.0, 2745000.0, 10.0, 10.0)
    mask = np.zeros((200, 200), dtype=np.uint8)

    # Region 1: 50x50 px = 500m x 500m = 250,000 m² = 25.0 ha, perimeter = 2,000 m
    mask[10:60, 10:60] = 1
    # Region 2: 20x30 px = 200m x 300m = 60,000 m² = 6.0 ha, perimeter = 1,000 m
    mask[120:140, 120:150] = 1

    geo = extract_geospatial_features(mask, crs="EPSG:32640", transform=transform)

    assert geo.georeferenced is True
    assert geo.geospatial_measurements_available is True
    assert geo.source_crs == "EPSG:32640"
    assert geo.output_crs == "EPSG:4326"
    assert geo.polygon_count == 2

    # Geodesic area should match ~310,000 m² (31 ha) and perimeter ~3,000 m within <1%
    assert geo.total_area_m2 == pytest.approx(310_000.0, rel=0.01)
    assert geo.total_area_hectares == pytest.approx(31.0, rel=0.01)
    assert geo.total_perimeter_m == pytest.approx(3_000.0, rel=0.01)

    assert geo.centroid is not None
    assert 24.0 < geo.centroid["lat"] < 25.5
    assert 56.5 < geo.centroid["lon"] < 58.0

    assert geo.bounding_box is not None and len(geo.bounding_box) == 4
    min_lon, min_lat, max_lon, max_lat = geo.bounding_box
    assert min_lon < max_lon and min_lat < max_lat

    # Validate GeoJSON FeatureCollection
    assert geo.geojson is not None
    assert geo.geojson["type"] == "FeatureCollection"
    assert len(geo.geojson["features"]) == 2
    for feat in geo.geojson["features"]:
        assert feat["type"] == "Feature"
        geom = shape(feat["geometry"])
        assert geom.is_valid
        assert geom.geom_type in ("Polygon", "MultiPolygon")
        assert feat["properties"]["area_m2"] > 0
        assert feat["properties"]["perimeter_m"] > 0


def test_unreferenced_image_marks_geospatial_unavailable():
    """Verify images without CRS/transform do NOT fabricate coordinates or metric areas."""
    mask = np.zeros((100, 100), dtype=np.uint8)
    mask[20:50, 20:50] = 1

    post = postprocess_prediction(mask, crs=None, transform=None)

    assert post.refinement.cleaned_pixel_count > 0
    assert post.geospatial.georeferenced is False
    assert post.geospatial.geospatial_measurements_available is False
    assert post.geospatial.geojson is None
    assert post.geospatial.total_area_m2 is None
    assert post.geospatial.total_area_hectares is None
    assert post.geospatial.total_perimeter_m is None
    assert post.geospatial.centroid is None
    assert post.geospatial.bounding_box is None
    assert post.geospatial.unavailable_reason is not None


def test_api_predict_png_geospatial_unavailable():
    """Verify POST /api/predict on PNG returns postprocessing stats and marks geo unavailable."""
    arr = np.full((128, 128, 3), 120, dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    buf.seek(0)

    res = client.post(
        "/api/predict",
        files={"file": ("no_crs.png", buf, "image/png")},
        data={"threshold": 0.5},
    )
    assert res.status_code == 200
    data = res.json()

    assert data["geospatial_measurements_available"] is False
    assert data["geojson"] is None
    assert data["spill_area_m2"] is None
    assert data["centroid"] is None
    assert data["postprocessing_stats"] is not None
    assert data["cleaned_mask_url"] == f"/api/results/{data['prediction_id']}/cleaned-mask"

    # Verify cleaned-mask endpoint serves PNG
    cleaned_res = client.get(data["cleaned_mask_url"])
    assert cleaned_res.status_code == 200
    assert cleaned_res.headers["content-type"] == "image/png"


def test_api_predict_geotiff_returns_geospatial_metrics():
    """Verify POST /api/predict on georeferenced GeoTIFF computes CRS-aware metrics & GeoJSON."""
    arr = np.full((3, 128, 128), 180, dtype=np.uint8)
    # Create a dark slick patch in the center to trigger positive prediction
    arr[:, 30:90, 30:90] = 15

    transform = from_origin(57.20, 24.85, 0.0001, 0.0001)
    buf = io.BytesIO()
    with rasterio.open(
        buf,
        "w",
        driver="GTiff",
        height=128,
        width=128,
        count=3,
        dtype="uint8",
        crs="EPSG:4326",
        transform=transform,
    ) as dst:
        dst.write(arr)
    buf.seek(0)

    res = client.post(
        "/api/predict",
        files={"file": ("gulf_sar.tif", buf, "image/tiff")},
        data={"threshold": 0.1, "norm_method": "minmax"},
    )
    assert res.status_code == 200
    data = res.json()

    assert data["geospatial"]["is_geotiff"] is True
    assert data["geospatial"]["crs"] == "EPSG:4326"
    assert data["geospatial_measurements_available"] is True
    assert data["geojson"] is not None
    assert data["geojson"]["type"] == "FeatureCollection"
    assert data["spill_area_m2"] is not None
    assert data["spill_area_hectares"] is not None
    assert data["spill_perimeter_m"] is not None
    assert data["cleaned_mask_url"] is not None
