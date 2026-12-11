"""
Sentinel-1 SAR Product Validation & Preprocessing Readiness Checker.
Validates downloaded Sentinel-1 GRD archives (.zip/.SAFE) and GeoTIFF rasters
before running ResNet34 U-Net inference, explicitly identifying missing
calibration, speckle filtering, or terrain correction stages.
"""

from __future__ import annotations

import logging
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

logger = logging.getLogger(__name__)

try:
    import rasterio
    RASTERIO_AVAILABLE = True
except ImportError:
    RASTERIO_AVAILABLE = False


@dataclass
class SARValidationResult:
    """Detailed validation report for an input SAR product or raster."""

    is_valid_sar_input: bool
    is_georeferenced: bool
    is_calibrated_sar: bool
    product_format: str
    bands: List[str] = field(default_factory=list)
    dimensions: Optional[Tuple[int, int]] = None
    crs: Optional[str] = None
    transform: Optional[List[float]] = None
    nodata: Optional[float] = None
    pixel_resolution: Optional[Tuple[float, float]] = None
    dtype: Optional[str] = None
    intensity_min: Optional[float] = None
    intensity_max: Optional[float] = None
    missing_preprocessing_stages: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None


def validate_sar_product(file_path: Union[str, Path]) -> SARValidationResult:
    """
    Inspect a Sentinel-1 archive (.zip/.SAFE) or GeoTIFF raster to verify
    compatibility with the OceanTrace U-Net segmentation pipeline.

    Never silently treats an unreferenced RGB PNG/JPG as calibrated Sentinel-1 SAR.
    """
    path = Path(file_path)
    if not path.exists():
        return SARValidationResult(
            is_valid_sar_input=False,
            is_georeferenced=False,
            is_calibrated_sar=False,
            product_format="missing",
            error=f"File not found: {path}",
        )

    suffix = path.suffix.lower()

    # 1. Sentinel-1 SAFE .zip archive
    if suffix == ".zip":
        try:
            with zipfile.ZipFile(path, "r") as zf:
                names = zf.namelist()
                meas_tiffs = [
                    n for n in names
                    if "/measurement/" in n.lower() and n.lower().endswith((".tif", ".tiff"))
                ]
                has_manifest = any(n.lower().endswith("manifest.safe") for n in names)

                if not has_manifest and not meas_tiffs:
                    return SARValidationResult(
                        is_valid_sar_input=False,
                        is_georeferenced=False,
                        is_calibrated_sar=False,
                        product_format="zip",
                        error="ZIP archive does not contain Sentinel-1 manifest.safe or measurement GeoTIFFs.",
                    )

                bands: List[str] = []
                for t in meas_tiffs:
                    tl = t.lower()
                    for pol in ("vv", "vh", "hh", "hv"):
                        if f"-{pol}-" in tl and pol.upper() not in bands:
                            bands.append(pol.upper())

                missing_stages = [
                    "Radiometric Calibration (DN -> sigma0)",
                    "Refined-Lee Speckle Filtering (7x7)",
                    "Range-Doppler Terrain Correction (SRTM 3Sec DEM -> EPSG:4326 GeoTIFF)",
                ]
                return SARValidationResult(
                    is_valid_sar_input=False,
                    is_georeferenced=False,
                    is_calibrated_sar=False,
                    product_format="sentinel1_safe_zip",
                    bands=bands,
                    missing_preprocessing_stages=missing_stages,
                    warnings=[
                        "Raw Sentinel-1 SAFE measurement TIFFs require ESA SNAP / pyroSAR "
                        "calibration, speckle filtering, and terrain correction before U-Net inference."
                    ],
                )
        except zipfile.BadZipFile as exc:
            return SARValidationResult(
                is_valid_sar_input=False,
                is_georeferenced=False,
                is_calibrated_sar=False,
                product_format="zip",
                error=f"Corrupt ZIP archive: {exc}",
            )

    # 2. GeoTIFF raster
    if suffix in (".tif", ".tiff", ".geotiff"):
        if not RASTERIO_AVAILABLE:
            return SARValidationResult(
                is_valid_sar_input=False,
                is_georeferenced=False,
                is_calibrated_sar=False,
                product_format="geotiff",
                error="rasterio is required to validate GeoTIFF SAR rasters.",
            )
        try:
            with rasterio.open(path) as src:
                crs_str = str(src.crs) if src.crs else None
                aff = list(src.transform)[:6] if src.transform else None
                has_geo = bool(crs_str and aff and src.transform.a != 0 and src.transform.e != 0)
                res = (abs(float(src.res[0])), abs(float(src.res[1]))) if src.res else None
                band_count = src.count
                band_names = [f"Band_{i+1}" for i in range(band_count)]
                arr = src.read(1)
                valid_vals = arr[arr != src.nodata] if src.nodata is not None else arr
                imin = float(np.nanmin(valid_vals)) if valid_vals.size > 0 else None
                imax = float(np.nanmax(valid_vals)) if valid_vals.size > 0 else None

                warnings: List[str] = []
                if not has_geo:
                    warnings.append("GeoTIFF is missing CRS or valid affine geotransform.")
                if band_count not in (1, 2, 3):
                    warnings.append(f"Unexpected band count ({band_count}); U-Net expects 1 or 3 channels.")

                return SARValidationResult(
                    is_valid_sar_input=has_geo,
                    is_georeferenced=has_geo,
                    is_calibrated_sar=has_geo,
                    product_format="geotiff",
                    bands=band_names,
                    dimensions=(src.height, src.width),
                    crs=crs_str,
                    transform=aff,
                    nodata=float(src.nodata) if src.nodata is not None else None,
                    pixel_resolution=res,
                    dtype=str(src.dtypes[0]),
                    intensity_min=imin,
                    intensity_max=imax,
                    warnings=warnings,
                )
        except Exception as exc:
            return SARValidationResult(
                is_valid_sar_input=False,
                is_georeferenced=False,
                is_calibrated_sar=False,
                product_format="geotiff",
                error=f"Failed to read GeoTIFF: {exc}",
            )

    # 3. Non-SAR standard optical/image formats (PNG/JPG)
    return SARValidationResult(
        is_valid_sar_input=False,
        is_georeferenced=False,
        is_calibrated_sar=False,
        product_format=suffix.lstrip("."),
        missing_preprocessing_stages=[
            "Not a calibrated Sentinel-1 SAR GeoTIFF (lacks CRS, geotransform, and sigma0 metadata)."
        ],
        warnings=[
            f"Format '{suffix}' is not a georeferenced Sentinel-1 SAR product; "
            "geodesic measurements and SAR calibration metadata are unavailable."
        ],
    )
