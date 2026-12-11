"""
CRS-aware polygon extraction and WGS84 geodesic measurement utilities for OceanTrace.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Union

import numpy as np
from pyproj import CRS, Geod, Transformer
from rasterio.features import shapes as rasterio_shapes
from rasterio.transform import Affine
from shapely.geometry import mapping, shape
from shapely.ops import transform as shapely_transform
from shapely.ops import unary_union

logger = logging.getLogger(__name__)

WGS84_GEOD = Geod(ellps="WGS84")


@dataclass
class GeospatialAnalysisResult:
    """Structured geospatial postprocessing output."""

    georeferenced: bool
    geospatial_measurements_available: bool
    source_crs: Optional[str] = None
    output_crs: Optional[str] = None
    polygon_count: int = 0
    total_area_m2: Optional[float] = None
    total_area_hectares: Optional[float] = None
    total_perimeter_m: Optional[float] = None
    bounding_box: Optional[List[float]] = None  # [min_lon, min_lat, max_lon, max_lat]
    centroid: Optional[Dict[str, float]] = None  # {"lat": ..., "lon": ...}
    individual_polygons: List[Dict[str, Any]] = field(default_factory=list)
    geojson: Optional[Dict[str, Any]] = None
    unavailable_reason: Optional[str] = None


def _to_affine(transform: Union[Affine, Sequence[float]]) -> Affine:
    if isinstance(transform, Affine):
        return transform
    vals = list(transform)
    if len(vals) < 6:
        raise ValueError(f"Expected at least 6 affine transform coefficients, got {len(vals)}")
    return Affine(*vals[:6])


def _is_valid_georeferencing(
    crs: Optional[Union[str, CRS]],
    transform: Optional[Union[Affine, Sequence[float]]],
) -> bool:
    if crs is None or transform is None:
        return False
    try:
        CRS.from_user_input(crs)
        aff = _to_affine(transform)
        # Identity pixel transform with zero scale/degenerate determinant is not geographic
        if aff.a == 0 or aff.e == 0:
            return False
        return True
    except Exception:
        return False


def extract_geospatial_features(
    binary_mask: np.ndarray,
    crs: Optional[Union[str, CRS]] = None,
    transform: Optional[Union[Affine, Sequence[float]]] = None,
) -> GeospatialAnalysisResult:
    """
    Convert a cleaned binary segmentation mask into WGS84 GeoJSON polygons and
    compute exact geodesic area (m², hectares), perimeter (m), centroid, and bounds.

    If reliable georeferencing (CRS + affine transform) is absent, geographic
    measurements are explicitly marked unavailable rather than fabricated.
    """
    mask_u8 = (np.asarray(binary_mask) > 0).astype(np.uint8)

    if not _is_valid_georeferencing(crs, transform):
        return GeospatialAnalysisResult(
            georeferenced=False,
            geospatial_measurements_available=False,
            source_crs=str(crs) if crs else None,
            output_crs=None,
            polygon_count=0,
            unavailable_reason=(
                "Input image lacks reliable CRS and affine geotransform; "
                "geographic coordinates and geodesic measurements are unavailable."
            ),
        )

    src_crs = CRS.from_user_input(crs)
    src_crs_str = src_crs.to_string()
    wgs84_crs = CRS.from_epsg(4326)
    affine = _to_affine(transform)

    # Empty mask with valid georeferencing
    if int(mask_u8.sum()) == 0:
        return GeospatialAnalysisResult(
            georeferenced=True,
            geospatial_measurements_available=True,
            source_crs=src_crs_str,
            output_crs="EPSG:4326",
            polygon_count=0,
            total_area_m2=0.0,
            total_area_hectares=0.0,
            total_perimeter_m=0.0,
            bounding_box=None,
            centroid=None,
            individual_polygons=[],
            geojson={"type": "FeatureCollection", "features": []},
        )

    transformer: Optional[Transformer] = None
    if src_crs != wgs84_crs:
        transformer = Transformer.from_crs(src_crs, wgs84_crs, always_xy=True)

    features: List[Dict[str, Any]] = []
    individual_metrics: List[Dict[str, Any]] = []
    wgs84_geoms = []

    region_idx = 0
    for geom_dict, val in rasterio_shapes(mask_u8, mask=(mask_u8 > 0), transform=affine):
        if int(val) != 1:
            continue

        poly_src = shape(geom_dict)
        if not poly_src.is_valid:
            poly_src = poly_src.buffer(0)
        if poly_src.is_empty:
            continue

        if transformer is not None:
            poly_wgs84 = shapely_transform(transformer.transform, poly_src)
        else:
            poly_wgs84 = poly_src

        if not poly_wgs84.is_valid:
            poly_wgs84 = poly_wgs84.buffer(0)
        if poly_wgs84.is_empty:
            continue

        area_signed, perimeter_m = WGS84_GEOD.geometry_area_perimeter(poly_wgs84)
        area_m2 = round(abs(float(area_signed)), 2)
        area_ha = round(area_m2 / 10_000.0, 4)
        perim_m = round(abs(float(perimeter_m)), 2)

        centroid_pt = poly_wgs84.centroid
        min_lon, min_lat, max_lon, max_lat = [round(float(x), 6) for x in poly_wgs84.bounds]

        region_idx += 1
        props = {
            "region_id": region_idx,
            "area_m2": area_m2,
            "area_hectares": area_ha,
            "perimeter_m": perim_m,
            "centroid_lat": round(float(centroid_pt.y), 6),
            "centroid_lon": round(float(centroid_pt.x), 6),
            "bounding_box": [min_lon, min_lat, max_lon, max_lat],
        }

        features.append(
            {
                "type": "Feature",
                "id": region_idx,
                "geometry": mapping(poly_wgs84),
                "properties": props,
            }
        )
        individual_metrics.append(props)
        wgs84_geoms.append(poly_wgs84)

    if not wgs84_geoms:
        return GeospatialAnalysisResult(
            georeferenced=True,
            geospatial_measurements_available=True,
            source_crs=src_crs_str,
            output_crs="EPSG:4326",
            polygon_count=0,
            total_area_m2=0.0,
            total_area_hectares=0.0,
            total_perimeter_m=0.0,
            bounding_box=None,
            centroid=None,
            individual_polygons=[],
            geojson={"type": "FeatureCollection", "features": []},
        )

    union_geom = unary_union(wgs84_geoms)
    total_area_m2 = round(sum(p["area_m2"] for p in individual_metrics), 2)
    total_area_ha = round(total_area_m2 / 10_000.0, 4)
    total_perimeter_m = round(sum(p["perimeter_m"] for p in individual_metrics), 2)

    u_min_lon, u_min_lat, u_max_lon, u_max_lat = [round(float(x), 6) for x in union_geom.bounds]
    u_centroid = union_geom.centroid

    geojson_fc = {
        "type": "FeatureCollection",
        "properties": {
            "source_crs": src_crs_str,
            "output_crs": "EPSG:4326",
            "polygon_count": len(features),
            "total_area_m2": total_area_m2,
            "total_area_hectares": total_area_ha,
            "total_perimeter_m": total_perimeter_m,
        },
        "features": features,
    }

    return GeospatialAnalysisResult(
        georeferenced=True,
        geospatial_measurements_available=True,
        source_crs=src_crs_str,
        output_crs="EPSG:4326",
        polygon_count=len(features),
        total_area_m2=total_area_m2,
        total_area_hectares=total_area_ha,
        total_perimeter_m=total_perimeter_m,
        bounding_box=[u_min_lon, u_min_lat, u_max_lon, u_max_lat],
        centroid={
            "lat": round(float(u_centroid.y), 6),
            "lon": round(float(u_centroid.x), 6),
        },
        individual_polygons=individual_metrics,
        geojson=geojson_fc,
    )
